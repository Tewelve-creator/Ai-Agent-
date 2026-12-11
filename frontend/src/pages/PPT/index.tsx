import { useCallback, useEffect, useLayoutEffect, useMemo, useRef, useState, type Dispatch, type KeyboardEvent, type ReactNode, type SetStateAction } from "react";
import { createPortal } from "react-dom";
import {
  BarChartOutlined,
  CalendarOutlined,
  DeleteOutlined,
  DownloadOutlined,
  EditOutlined,
  HomeOutlined,
  LineChartOutlined,
  LoadingOutlined,
  PieChartOutlined,
  PlayCircleOutlined,
  PlusOutlined,
  RadarChartOutlined,
  RedoOutlined,
  RightOutlined,
  UndoOutlined,
  UserOutlined
} from "@ant-design/icons";
import { Button, Input, InputNumber, Modal, Select, Switch, Tag, message as antMessage, notification } from "antd";
import { useSearchParams } from "react-router-dom";
import {
  generatePpt,
  generatePptNotes,
  generatePptOutline,
  getPptConfig,
  illustratePpt,
  illustratePptSlide,
  pptApiErrorMessage,
  type PptSlide
} from "../../services/assistant";
import { downloadWithAuth, fetchWithAuth, normalizeApiMediaUrl } from "../../utils/ownerId";
import { consumePptDraft, normalizeSlideLayouts, softClampText } from "../../utils/pptDraft";
import { SlideChartPreview } from "../../components/ppt/SlideChartPreview";
import {
  buildSampleChart,
  canIllustrateSlide,
  recommendCharts,
  recommendIconAccents,
  recommendImageMaterial,
  recommendLayouts,
  type ChartKind,
  type SlideLayoutKind
} from "../../utils/pptMaterials";
import { isPptExampleId } from "../../utils/pptExample";
import {
  createEmptyRecord,
  formatRecordTime,
  loadWorkspaceState,
  normalizePptStyle,
  pickInitialRecord,
  removeWorkspaceRecord,
  saveWorkspaceState,
  upsertWorkspaceRecord,
  type PptWorkspaceRecord
} from "../../utils/pptWorkspace";
import { useNotificationStore } from "../../stores/notifications";
import "./ppt.css";

/** 预览与放映统一设计稿宽度，放映时整体等比放大 */
const SLIDE_DESIGN_WIDTH = 920;
const SLIDE_DESIGN_HEIGHT = (SLIDE_DESIGN_WIDTH * 9) / 16;

type Slide = PptSlide & {
  layout?: PptSlide["layout"] | "card-grid" | "layers" | "timeline" | "kpi-trend";
  chart?: {
    kind?: ChartKind;
    title?: string;
    categories: string[];
    series: { name: string; values: number[]; color?: string }[];
  };
};

function normalizeSlideImage(slide: Slide): Slide {
  const image = slide.image;
  if (!image) return slide;
  const filename = image.filename?.trim();
  const url = image.url?.trim();
  const normalized = url ? normalizeApiMediaUrl(url) : filename ? `/api/v1/ppt/image/${filename}` : "";
  if (!normalized || normalized === url) return slide;
  return { ...slide, image: { ...image, url: normalized } };
}

function normalizeDeckSlides(slides: Slide[]): Slide[] {
  return slides.map((s) => normalizeSlideImage(s));
}

/** 将「编辑大纲」文本解析回 slides，尽量保留原页 layout / 配图 / 备注 */
function parseOutlineTextToSlides(text: string, prev: Slide[]): Slide[] {
  const lines = text.replace(/\r\n/g, "\n").split("\n");
  const pages: { title: string; bullets: string[]; content: string }[] = [];
  let current: { title: string; bullets: string[]; content: string } | null = null;

  for (const raw of lines) {
    const line = raw.trimEnd();
    const titleMatch = line.match(/^\s*(\d+)[\.．、)\]]\s*(.+)$/);
    if (titleMatch) {
      if (current) pages.push(current);
      current = {
        title: titleMatch[2].trim() || `第 ${titleMatch[1]} 页`,
        bullets: [],
        content: ""
      };
      continue;
    }
    if (!current) continue;
    const bodyMatch = line.match(/^\s*【正文】\s*(.*)$/);
    if (bodyMatch) {
      const part = bodyMatch[1].trim();
      current.content = current.content ? `${current.content}\n${part}` : part;
      continue;
    }
    const bulletMatch = line.match(/^\s*[-•·*]\s+(.+)$/);
    if (bulletMatch) {
      const b = bulletMatch[1].trim();
      if (b) current.bullets.push(b);
      continue;
    }
    const trimmed = line.trim();
    if (!trimmed) continue;
    if (current.content) {
      current.content = `${current.content}\n${trimmed}`;
    } else if (current.bullets.length === 0) {
      current.bullets.push(trimmed);
    }
  }
  if (current) pages.push(current);
  if (!pages.length) return prev;

  return pages.map((p, i) => {
    const base = prev[i] || ({ title: "", bullets: [] } as Slide);
    const next: Slide = {
      ...base,
      title: p.title || base.title || `第 ${i + 1} 页`,
      bullets: p.bullets.length ? p.bullets.slice(0, 12) : base.bullets || []
    };
    if (p.content.trim()) next.content = p.content.trim();
    else if ("content" in next && !p.content.trim()) {
      // 用户清空正文行时保留原正文，避免误删
    }
    return next;
  });
}

/** 带 Owner 票据加载配图（img 无法带自定义 Header） */
function AuthImage({
  src,
  className,
  alt,
  onLoadFailed
}: {
  src: string;
  className?: string;
  alt?: string;
  onLoadFailed?: () => void;
}) {
  const [blobUrl, setBlobUrl] = useState<string | null>(null);
  const [failed, setFailed] = useState(false);
  const normalizedSrc = normalizeApiMediaUrl(src);
  const failedHandlerRef = useRef(onLoadFailed);
  failedHandlerRef.current = onLoadFailed;
  useEffect(() => {
    let cancelled = false;
    let objectUrl: string | null = null;
    setFailed(false);
    setBlobUrl(null);
    if (!normalizedSrc) {
      setFailed(true);
      failedHandlerRef.current?.();
      return;
    }
    void (async () => {
      try {
        const res = await fetchWithAuth(normalizedSrc);
        if (!res.ok || cancelled) {
          if (!cancelled) {
            setFailed(true);
            failedHandlerRef.current?.();
          }
          return;
        }
        const blob = await res.blob();
        if (!blob.size) {
          if (!cancelled) {
            setFailed(true);
            failedHandlerRef.current?.();
          }
          return;
        }
        const next = URL.createObjectURL(blob);
        if (cancelled) {
          URL.revokeObjectURL(next);
          return;
        }
        objectUrl = next;
        setBlobUrl(next);
      } catch {
        if (!cancelled) {
          setFailed(true);
          failedHandlerRef.current?.();
        }
      }
    })();
    return () => {
      cancelled = true;
      if (objectUrl) URL.revokeObjectURL(objectUrl);
    };
  }, [normalizedSrc]);
  if (failed) {
    return (
      <div
        className={`${className || ""} flex items-center justify-center bg-slate-800/60 text-slate-400 text-xs px-2 text-center`}
        aria-label="配图加载失败"
      >
        配图加载失败
      </div>
    );
  }
  if (!blobUrl) {
    return <div className={`${className || ""} bg-slate-700/40 animate-pulse`} aria-hidden />;
  }
  return <img src={blobUrl} className={className} alt={alt || ""} />;
}

type DeckSnapshot = {
  title: string;
  subtitle: string;
  slides: Slide[];
  activeIndex: number;
};

const THEMES = [
  {
    name: "科技蓝",
    hint: "深蓝商务 · 科技稳重",
    color: "#246BFE",
    bg: "#0B1220",
    bgAlt: "#111A2E",
    card: "#16223A",
    accent: "#246BFE",
    accentSoft: "#1A3A7A",
    title: "#F8FAFC",
    body: "#E2E8F0",
    muted: "#94A3B8",
    dark: true
  },
  {
    name: "流光深空",
    hint: "黑底青绿流光 · 高端发布会",
    variant: "aurora" as const,
    color: "#00E5CC",
    bg: "#000408",
    bgAlt: "#001820",
    card: "#0A2830",
    accent: "#00E5CC",
    accentSoft: "#10B981",
    title: "#FFFFFF",
    body: "#E2F8F5",
    muted: "#7DD3C0",
    dark: true
  },
  {
    name: "商务灰",
    hint: "沉稳灰蓝 · 汇报述职",
    color: "#64748B",
    bg: "#1E293B",
    bgAlt: "#27354A",
    card: "#334155",
    accent: "#64748B",
    accentSoft: "#3F4F66",
    title: "#F8FAFC",
    body: "#E2E8F0",
    muted: "#94A3B8",
    dark: true
  },
  {
    name: "专业商务",
    hint: "深蓝专业 · 方案路演",
    color: "#2E75B6",
    bg: "#0F2744",
    bgAlt: "#163558",
    card: "#1F4E79",
    accent: "#2E75B6",
    accentSoft: "#1A4A7A",
    title: "#F8FAFC",
    body: "#E2E8F0",
    muted: "#94A3B8",
    dark: true
  }
];

type ThemeSpec = (typeof THEMES)[number];

/** 根据主题深浅返回幻灯片画布文字类名 */
const slideInput = (dark: boolean) =>
  `ppt-slide-field ${dark ? "!text-white" : "!text-slate-900"}`;
const slideInputChip = (dark: boolean) =>
  `ppt-slide-field ppt-slide-chip-input ${dark ? "!text-white" : "!text-slate-900"} !text-xs`;
const slideContentText = (dark: boolean) => (dark ? "text-white" : "text-slate-900");
const slideMutedText = (dark: boolean) =>
  dark ? "text-white/80" : "text-slate-600";

type SlideKind =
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

const SLIDE_LAYOUTS: SlideKind[] = [
  "cover",
  "toc",
  "content",
  "card-grid",
  "kpi-trend",
  "layers",
  "timeline",
  "comparison",
  "chart",
  "summary",
  "closing"
];

function splitBullet(bullet: string): { title: string; desc: string } {
  for (const sep of ["：", " - ", " — ", ": "]) {
    if (bullet.includes(sep)) {
      const [title, ...rest] = bullet.split(sep);
      return { title: title.trim(), desc: rest.join(sep).trim() };
    }
  }
  return { title: bullet.trim(), desc: "" };
}

function parsePipeBullet(bullet: string): string[] {
  // 兼容全角｜与半角|
  return bullet
    .split(/[｜|]/)
    .map((s) => s.trim())
    .filter(Boolean);
}

/** 时间线步骤：兼容「01｜标题｜说明」「01. 标题：说明」「标题：说明」 */
function parseTimelineStep(bullet: string, index: number): { num: string; title: string; desc: string } {
  const fallbackNum = String(index + 1).padStart(2, "0");
  const pipes = parsePipeBullet(bullet);
  if (pipes.length >= 2) {
    const numOnly = /^0?\d{1,2}$/.test(pipes[0]);
    if (numOnly) {
      return {
        num: pipes[0].padStart(2, "0"),
        title: pipes[1] || "",
        desc: pipes.slice(2).join(" ")
      };
    }
    return { num: fallbackNum, title: pipes[0], desc: pipes.slice(1).join(" ") };
  }
  const numbered = bullet.match(/^(\d{1,2})[\.、．\s]+(.+)$/);
  if (numbered) {
    const { title, desc } = splitBullet(numbered[2]);
    return { num: numbered[1].padStart(2, "0"), title, desc };
  }
  const { title, desc } = splitBullet(bullet);
  if (title.length > 16 && !desc) {
    const parts = title.split(/[、，,；;]/).map((s) => s.trim()).filter(Boolean);
    if (parts.length >= 2) {
      return {
        num: fallbackNum,
        title: parts[0].slice(0, 14),
        desc: parts.slice(1).join("、").slice(0, 48)
      };
    }
    return { num: fallbackNum, title: title.slice(0, 14), desc: title.slice(14, 56) };
  }
  return { num: fallbackNum, title: (title || bullet).slice(0, 16), desc: desc.slice(0, 56) };
}

/** KPI 卡：兼容「3×｜标题｜说明」与「3× 标题：说明」 */
function parseKpiBullet(bullet: string): { value: string; title: string; desc: string } {
  const pipes = parsePipeBullet(bullet);
  if (pipes.length >= 2) {
    return { value: pipes[0], title: pipes[1] || "", desc: pipes.slice(2).join(" ") };
  }
  const m = bullet.match(/^([^\s]{1,8})\s+(.+)$/);
  if (m) {
    const { title, desc } = splitBullet(m[2]);
    return { value: m[1], title, desc };
  }
  const { title, desc } = splitBullet(bullet);
  return { value: title.slice(0, 6) || "—", title: title, desc };
}

function SlideHeader({
  themeColor,
  icon,
  title,
  subtitle,
  compact,
  isDark,
  editable,
  onTitleChange,
  onBlur
}: {
  themeColor: string;
  icon: string;
  title: string;
  subtitle?: string;
  compact: SlideCompact;
  isDark: boolean;
  editable: boolean;
  onTitleChange?: (v: string) => void;
  onBlur?: () => void;
}) {
  return (
    <div className="shrink-0">
      <div className={`flex items-center gap-2 ${compact.headerMb}`}>
        <span
          className={`rounded-xl flex items-center justify-center shrink-0 text-white ${compact.headerIcon}`}
          style={{ background: themeColor }}
        >
          {icon}
        </span>
        <SlideField
          editable={editable}
          value={title}
          className={`!flex-1 !font-semibold !p-0 ${compact.title} ${slideInput(isDark)}`}
          onBlur={onBlur}
          onChange={onTitleChange}
        />
      </div>
      {subtitle ? (
        <div className={`${compact.subtitle} ${slideMutedText(isDark)} mb-2`}>{subtitle}</div>
      ) : null}
    </div>
  );
}

type SlideCompact = {
  canvasPad: string;
  title: string;
  subtitle: string;
  bullet: string;
  bulletSpace: string;
  bulletPad: string;
  icon: string;
  headerIcon: string;
  headerMb: string;
  contentText: string;
  tocGap: string;
  tocNum: string;
};

function getSlideKind(index: number, slide: Slide | undefined): SlideKind {
  const layout = slide?.layout;
  if (layout && SLIDE_LAYOUTS.includes(layout as SlideKind)) {
    return layout as SlideKind;
  }
  if (index === 0) return "cover";
  if (/目录|议程|大纲|CONTENTS|TABLE OF/i.test(slide?.title || "")) return "toc";
  if (/对比|比较|优劣|差异|方案对比|竞品/i.test(slide?.title || "")) return "comparison";
  if (/数据|统计|趋势|增长|图表|占比|销量|营收|用户量|渗透率/i.test(`${slide?.title || ""} ${slide?.content || ""}`)) {
    return "chart";
  }
  if (/总结|展望|谢谢|Q&A|致谢|结语|CONCLUSION/i.test(slide?.title || "")) return "closing";
  return "content";
}

/** 流光深空：黑底 + 青绿螺旋光轨（对齐高端发布会封面） */
function AuroraFlowDecor({ accent }: { accent: string }) {
  return (
    <>
      <div
        className="absolute inset-0 pointer-events-none"
        style={{
          background:
            "linear-gradient(145deg, #000408 0%, #001018 38%, #002028 62%, #001820 100%)"
        }}
      />
      <div
        className="absolute pointer-events-none"
        style={{
          right: "-18%",
          top: "-28%",
          width: "88%",
          height: "135%",
          background: `radial-gradient(ellipse 42% 42% at 56% 50%, ${hexToRgba("#00E5CC", 0.38)} 0%, ${hexToRgba("#10B981", 0.16)} 38%, transparent 72%)`,
          filter: "blur(1px)"
        }}
      />
      <div
        className="absolute pointer-events-none"
        style={{
          right: "-8%",
          top: "-12%",
          width: "78%",
          height: "118%",
          background: `conic-gradient(from 228deg at 58% 52%, transparent 0deg, ${hexToRgba("#00E5CC", 0.5)} 22deg, transparent 48deg, ${hexToRgba("#34D399", 0.38)} 72deg, transparent 98deg, ${hexToRgba("#00E5CC", 0.32)} 128deg, transparent 168deg, ${hexToRgba("#10B981", 0.28)} 210deg, transparent 280deg)`,
          opacity: 0.92
        }}
      />
      <div
        className="absolute inset-0 pointer-events-none opacity-35"
        style={{
          backgroundImage: `repeating-linear-gradient(108deg, transparent, transparent 16px, ${hexToRgba("#00E5CC", 0.04)} 16px, ${hexToRgba("#00E5CC", 0.04)} 17px)`,
          transform: "skewX(-14deg) scale(1.15)",
          transformOrigin: "right center"
        }}
      />
      <div
        className="absolute inset-0 pointer-events-none"
        style={{
          background:
            "radial-gradient(ellipse 68% 58% at 28% 42%, transparent 28%, rgba(0,0,0,0.52) 100%)"
        }}
      />
      <div className="absolute left-0 top-0 bottom-0 w-[0.22rem] pointer-events-none" style={{ background: accent }} />
    </>
  );
}

/** 对齐 generate_template.pptx 右上装饰圆 + 左侧色条 */
function SlideDecorLayers({ theme, accent }: { theme: ThemeSpec; accent: string }) {
  if (theme.variant === "aurora") {
    return <AuroraFlowDecor accent={accent} />;
  }
  const softCircle = hexToRgba(theme.accentSoft, 0.35);
  const hardCircle = hexToRgba(theme.accent, 0.28);
  return (
    <>
      <div
        className="absolute rounded-full pointer-events-none"
        style={{
          right: "-6%",
          top: "-18%",
          width: "42%",
          height: "42%",
          background: softCircle
        }}
      />
      <div
        className="absolute rounded-full pointer-events-none"
        style={{
          right: "4%",
          top: "58%",
          width: "24%",
          height: "24%",
          background: hardCircle
        }}
      />
      <div className="absolute left-0 top-0 bottom-0 w-[0.22rem] pointer-events-none" style={{ background: accent }} />
    </>
  );
}

function hexToRgba(hex: string, alpha: number): string {
  const clean = hex.replace("#", "");
  const bigint = parseInt(clean.length === 3 ? clean.split("").map((c) => c + c).join("") : clean, 16);
  const r = (bigint >> 16) & 255;
  const g = (bigint >> 8) & 255;
  const b = bigint & 255;
  return `rgba(${r}, ${g}, ${b}, ${alpha})`;
}

function getSlideDensity(slide: Slide | undefined, kind: SlideKind): number {
  const bullets = slide?.bullets?.length ?? 0;
  const contentLen = slide?.content?.trim().length ?? 0;
  let score = bullets;
  // 正文越长，越早切换到紧凑字号，避免预览/放映裁切
  if (contentLen > 0) score += Math.ceil(contentLen / 55);
  if (slide?.image?.url) score += 2;
  if (slide?.chart) score += 2;
  if (kind === "toc") score += Math.max(0, bullets - 4) * 0.5;
  if (kind === "timeline") score += Math.max(0, bullets - 3) * 0.4;
  if (kind === "chart") score += Math.max(0, bullets - 3) * 0.5 + (contentLen > 80 ? 2 : 0);
  if (kind === "cover") score += Math.max(0, bullets - 3);
  return score;
}

function getSlideCompact(density: number): SlideCompact {
  if (density <= 4) {
    return {
      canvasPad: "p-8",
      title: "text-2xl",
      subtitle: "text-base",
      bullet: "text-[15px]",
      bulletSpace: "space-y-2.5",
      bulletPad: "py-2 px-3",
      icon: "h-7 w-7 text-sm",
      headerIcon: "h-10 w-10 text-lg",
      headerMb: "mb-3",
      contentText: "text-sm",
      tocGap: "gap-2.5",
      tocNum: "h-8 w-8 text-sm",
    };
  }
  if (density <= 6) {
    return {
      canvasPad: "p-7",
      title: "text-xl",
      subtitle: "text-sm",
      bullet: "text-sm",
      bulletSpace: "space-y-2",
      bulletPad: "py-1.5 px-2.5",
      icon: "h-6 w-6 text-xs",
      headerIcon: "h-9 w-9 text-base",
      headerMb: "mb-2.5",
      contentText: "text-xs",
      tocGap: "gap-2",
      tocNum: "h-7 w-7 text-xs",
    };
  }
  if (density <= 8) {
    return {
      canvasPad: "p-6",
      title: "text-lg",
      subtitle: "text-sm",
      bullet: "text-xs",
      bulletSpace: "space-y-1.5",
      bulletPad: "py-1 px-2",
      icon: "h-5 w-5 text-[10px]",
      headerIcon: "h-8 w-8 text-sm",
      headerMb: "mb-2",
      contentText: "text-[11px] leading-snug",
      tocGap: "gap-1.5",
      tocNum: "h-6 w-6 text-[10px]",
    };
  }
  return {
    canvasPad: "p-5",
    title: "text-base",
    subtitle: "text-xs",
    bullet: "text-[11px] leading-snug",
    bulletSpace: "space-y-1",
    bulletPad: "py-0.5 px-1.5",
    icon: "h-4 w-4 text-[9px]",
    headerIcon: "h-7 w-7 text-xs",
    headerMb: "mb-1.5",
    contentText: "text-[10px] leading-snug",
    tocGap: "gap-1",
    tocNum: "h-5 w-5 text-[9px]",
  };
}

function SlideField({
  editable,
  multiline,
  value,
  className,
  placeholder,
  autoSize,
  onChange,
  onBlur,
  onKeyDown
}: {
  editable: boolean;
  multiline?: boolean;
  value: string;
  className?: string;
  placeholder?: string;
  autoSize?: { minRows: number; maxRows: number };
  onChange?: (value: string) => void;
  onBlur?: () => void;
  onKeyDown?: (e: KeyboardEvent<HTMLInputElement | HTMLTextAreaElement>) => void;
}) {
  if (!editable) {
    return (
      <div className={`${className || ""} whitespace-pre-wrap break-words`}>
        {value || ""}
      </div>
    );
  }
  if (multiline) {
    return (
      <Input.TextArea
        value={value}
        autoSize={autoSize}
        variant="borderless"
        placeholder={placeholder}
        className={className}
        onBlur={onBlur}
        onChange={(e) => onChange?.(e.target.value)}
        onKeyDown={onKeyDown}
      />
    );
  }
  return (
    <Input
      value={value}
      variant="borderless"
      placeholder={placeholder}
      className={className}
      onBlur={onBlur}
      onChange={(e) => onChange?.(e.target.value)}
    />
  );
}

/** 画布内自适应缩放：内容超出时等比缩小，禁止滚动条 */
function SlideCanvasFit({ children, watchKey }: { children: ReactNode; watchKey: string }) {
  const outerRef = useRef<HTMLDivElement>(null);
  const innerRef = useRef<HTMLDivElement>(null);
  const [scale, setScale] = useState(1);

  const refit = useCallback(() => {
    const outer = outerRef.current;
    const inner = innerRef.current;
    if (!outer || !inner) return;

    // 先解除缩放，按自然高度测量，避免 overflow:hidden 裁切导致测不准
    inner.style.transform = "none";
    inner.style.width = "100%";
    inner.style.height = "auto";
    inner.style.maxHeight = "none";
    inner.style.overflow = "visible";

    const availW = outer.clientWidth;
    const availH = outer.clientHeight;
    if (availW <= 0 || availH <= 0) return;

    const needW = Math.max(inner.scrollWidth, inner.offsetWidth);
    const needH = Math.max(inner.scrollHeight, inner.offsetHeight);
    const scaleW = needW > availW ? availW / needW : 1;
    const scaleH = needH > availH ? availH / needH : 1;
    // 允许缩到更小，保证长文也能完整展示
    const next = Math.min(1, scaleW, scaleH);
    setScale(next < 0.995 ? Math.max(0.32, next * 0.97) : 1);
  }, []);

  useLayoutEffect(() => {
    refit();
    const outer = outerRef.current;
    const inner = innerRef.current;
    if (!outer || !inner) return;

    const ro = new ResizeObserver(() => refit());
    ro.observe(outer);
    ro.observe(inner);
    window.addEventListener("resize", refit);
    const raf = requestAnimationFrame(refit);
    // 字体/图片加载后再测一次
    const t1 = window.setTimeout(refit, 60);
    const t2 = window.setTimeout(refit, 220);
    return () => {
      ro.disconnect();
      window.removeEventListener("resize", refit);
      cancelAnimationFrame(raf);
      window.clearTimeout(t1);
      window.clearTimeout(t2);
    };
  }, [watchKey, refit]);

  const scaled = scale < 0.995;

  return (
    <div ref={outerRef} className="ppt-slide-fit-host flex-1 min-h-0 min-w-0 overflow-hidden">
      <div
        ref={innerRef}
        className="ppt-slide-fit-inner w-full"
        style={
          scaled
            ? {
                transform: `scale(${scale})`,
                transformOrigin: "top left",
                width: `${100 / scale}%`,
              }
            : undefined
        }
      >
        {children}
      </div>
    </div>
  );
}

function PptSlideshow({
  open,
  slideCount,
  onActiveIndexChange,
  onClose,
  renderSlide
}: {
  open: boolean;
  slideCount: number;
  activeIndex: number;
  onActiveIndexChange: Dispatch<SetStateAction<number>>;
  onClose: () => void;
  renderSlide: () => ReactNode;
}) {
  const rootRef = useRef<HTMLDivElement>(null);
  const stageRef = useRef<HTMLDivElement>(null);
  const openRef = useRef(open);
  const [slideKey, setSlideKey] = useState(0);
  const [stageScale, setStageScale] = useState(1);

  openRef.current = open;

  const bumpSlideAnim = useCallback(() => setSlideKey((k) => k + 1), []);

  const refitStage = useCallback(() => {
    const stage = stageRef.current;
    if (!stage) return;
    const w = stage.clientWidth;
    const h = stage.clientHeight;
    if (w <= 0 || h <= 0) return;
    // 按设计稿等比放大到舞台，保证放映与预览版式一致
    const next = Math.min(w / SLIDE_DESIGN_WIDTH, h / SLIDE_DESIGN_HEIGHT);
    setStageScale(next > 0.05 ? next : 1);
  }, []);

  const goPrev = useCallback(() => {
    onActiveIndexChange((i) => Math.max(i - 1, 0));
    bumpSlideAnim();
  }, [bumpSlideAnim, onActiveIndexChange]);

  const goNext = useCallback(() => {
    onActiveIndexChange((i) => Math.min(i + 1, Math.max(slideCount - 1, 0)));
    bumpSlideAnim();
  }, [bumpSlideAnim, onActiveIndexChange, slideCount]);

  useEffect(() => {
    if (!open) return;
    setSlideKey((k) => k + 1);
    const prevOverflow = document.body.style.overflow;
    document.body.style.overflow = "hidden";
    const el = rootRef.current;
    void el?.requestFullscreen?.().catch(() => {});
    return () => {
      document.body.style.overflow = prevOverflow;
      if (document.fullscreenElement === el) void document.exitFullscreen().catch(() => {});
    };
  }, [open]);

  useLayoutEffect(() => {
    if (!open) return;
    refitStage();
    const stage = stageRef.current;
    if (!stage) return;
    const ro = new ResizeObserver(refitStage);
    ro.observe(stage);
    window.addEventListener("resize", refitStage);
    document.addEventListener("fullscreenchange", refitStage);
    const raf = requestAnimationFrame(refitStage);
    const t1 = window.setTimeout(refitStage, 50);
    const t2 = window.setTimeout(refitStage, 200);
    return () => {
      ro.disconnect();
      window.removeEventListener("resize", refitStage);
      document.removeEventListener("fullscreenchange", refitStage);
      cancelAnimationFrame(raf);
      window.clearTimeout(t1);
      window.clearTimeout(t2);
    };
  }, [open, slideKey, refitStage]);

  useEffect(() => {
    if (!open) return;
    const onKey = (e: globalThis.KeyboardEvent) => {
      if (e.key === "Escape") {
        e.preventDefault();
        onClose();
        return;
      }
      if (e.key === "ArrowRight" || e.key === " " || e.key === "PageDown" || e.key === "Enter") {
        e.preventDefault();
        goNext();
        return;
      }
      if (e.key === "ArrowLeft" || e.key === "PageUp" || e.key === "Backspace") {
        e.preventDefault();
        goPrev();
        return;
      }
      if (e.key === "Home") {
        e.preventDefault();
        onActiveIndexChange(0);
        bumpSlideAnim();
        return;
      }
      if (e.key === "End") {
        e.preventDefault();
        onActiveIndexChange(Math.max(slideCount - 1, 0));
        bumpSlideAnim();
      }
    };
    const onFullscreen = () => {
      if (!document.fullscreenElement && openRef.current) onClose();
    };
    window.addEventListener("keydown", onKey);
    document.addEventListener("fullscreenchange", onFullscreen);
    return () => {
      window.removeEventListener("keydown", onKey);
      document.removeEventListener("fullscreenchange", onFullscreen);
    };
  }, [open, bumpSlideAnim, goNext, goPrev, onActiveIndexChange, onClose, slideCount]);

  if (!open) return null;

  return createPortal(
    <div ref={rootRef} className="ppt-slideshow">
      <div className="absolute inset-0 flex items-center justify-center">
        <div ref={stageRef} className="ppt-slideshow-stage">
          <div
            key={slideKey}
            className="ppt-slideshow-slide"
            style={{
              width: SLIDE_DESIGN_WIDTH,
              height: SLIDE_DESIGN_HEIGHT,
              transform: `scale(${stageScale})`
            }}
          >
            {renderSlide()}
          </div>
        </div>
      </div>

      <div className="ppt-slideshow-hit" aria-hidden>
        <button
          type="button"
          className="ppt-slideshow-hit-prev"
          aria-label="上一页"
          onClick={(e) => {
            e.stopPropagation();
            goPrev();
          }}
        />
        <button
          type="button"
          className="ppt-slideshow-hit-next"
          aria-label="下一页"
          onClick={(e) => {
            e.stopPropagation();
            goNext();
          }}
        />
      </div>
    </div>,
    document.body
  );
}

function notifyAssistantDraftImport(hint: string, downloadFilename?: string | null) {
  const key = `ppt-assistant-import-${Date.now()}`;
  notification.info({
    key,
    message: "已从助手带入",
    description: hint,
    placement: "topRight",
    duration: downloadFilename ? 8 : 4.5,
    btn: downloadFilename ? (
      <Button
        type="primary"
        size="small"
        icon={<DownloadOutlined />}
        onClick={() => {
          void downloadWithAuth(
            `/api/v1/ppt/download/${encodeURIComponent(downloadFilename)}`,
            downloadFilename
          ).catch(() => antMessage.error("下载失败"));
          notification.destroy(key);
        }}
      >
        下载 PPT
      </Button>
    ) : undefined,
  });
}

export default function PPTPage() {
  const [params] = useSearchParams();
  const [title, setTitle] = useState("未命名演示文稿");
  const [pages, setPages] = useState(3);
  const [style, setStyle] = useState("科技蓝");
  const [outlineLoadingFrom, setOutlineLoadingFrom] = useState<"toolbar" | "sidebar" | null>(null);
  const [illustrateLoading, setIllustrateLoading] = useState(false);
  const [exportLoading, setExportLoading] = useState(false);
  /** 默认开启：生成时每页带详细正文，而不只是大纲要点 */
  const [detailedContent, setDetailedContent] = useState(true);
  /** 默认开启：导出 PPT 时自动配图 */
  const [withImages, setWithImages] = useState(true);
  const [subtitle, setSubtitle] = useState("");
  const [slides, setSlides] = useState<Slide[]>([]);
  const [workspaceId, setWorkspaceId] = useState<string | null>(null);
  const [workspaceRecords, setWorkspaceRecords] = useState<PptWorkspaceRecord[]>([]);
  const [workspaceReady, setWorkspaceReady] = useState(false);
  const [activeIndex, setActiveIndex] = useState(0);
  const [playing, setPlaying] = useState(false);
  const [pptModelLabel, setPptModelLabel] = useState("加载中…");
  const [histTick, setHistTick] = useState(0);
  const [outlineEditorOpen, setOutlineEditorOpen] = useState(false);
  const [outlineDraft, setOutlineDraft] = useState("");
  const [notesLoading, setNotesLoading] = useState(false);
  const [rightPanelTab, setRightPanelTab] = useState<"ai" | "materials">("ai");
  const [materialImageLoading, setMaterialImageLoading] = useState(false);
  const historyRef = useRef<DeckSnapshot[]>([]);
  const futureRef = useRef<DeckSnapshot[]>([]);
  const skipPersistRef = useRef(true);
  const editSessionRef = useRef(false);

  const applyWorkspaceRecord = useCallback((record: PptWorkspaceRecord) => {
    setTitle(record.title);
    setSubtitle(record.subtitle);
    setPages(record.pages);
    setStyle(normalizePptStyle(record.style));
    setSlides(normalizeDeckSlides(normalizeSlideLayouts(record.slides as Slide[]) as Slide[]));
    setDetailedContent(record.detailedContent);
    setWithImages(record.withImages);
    setActiveIndex(0);
    setWorkspaceId(record.id);
    historyRef.current = [];
    futureRef.current = [];
    editSessionRef.current = false;
    setHistTick((n) => n + 1);
  }, []);

  const persistCurrentWorkspace = useCallback(() => {
    if (!workspaceId || isPptExampleId(workspaceId)) return;
    const record: PptWorkspaceRecord = {
      id: workspaceId,
      title: title.trim() || "未命名演示文稿",
      subtitle,
      pages,
      style,
      slides: JSON.parse(JSON.stringify(slides)) as Slide[],
      detailedContent,
      withImages,
      updatedAt: Date.now()
    };
    const next = upsertWorkspaceRecord(loadWorkspaceState(), record);
    setWorkspaceRecords(next.records);
    return record;
  }, [workspaceId, title, subtitle, pages, style, slides, detailedContent, withImages]);

  const switchWorkspaceRecord = useCallback(
    (id: string) => {
      if (id === workspaceId) return;
      persistCurrentWorkspace();
      const ws = loadWorkspaceState();
      const target = ws.records.find((r) => r.id === id);
      if (!target) return;
      skipPersistRef.current = true;
      applyWorkspaceRecord(target);
      const saved = saveWorkspaceState({ activeId: id, records: ws.records });
      setWorkspaceRecords(saved.records);
      window.requestAnimationFrame(() => {
        skipPersistRef.current = false;
      });
    },
    [workspaceId, persistCurrentWorkspace, applyWorkspaceRecord]
  );

  const createNewDeck = useCallback(() => {
    persistCurrentWorkspace();
    const empty = createEmptyRecord();
    const next = upsertWorkspaceRecord(loadWorkspaceState(), empty);
    setWorkspaceRecords(next.records);
    skipPersistRef.current = true;
    applyWorkspaceRecord(empty);
    window.requestAnimationFrame(() => {
      skipPersistRef.current = false;
    });
    antMessage.success("已新建空白 PPT");
  }, [persistCurrentWorkspace, applyWorkspaceRecord]);

  const deleteWorkspaceRecord = useCallback(
    (id: string) => {
      if (isPptExampleId(id)) return;
      const next = removeWorkspaceRecord(loadWorkspaceState(), id);
      setWorkspaceRecords(next.records);
      if (workspaceId === id) {
        const fallback = pickInitialRecord(next);
        if (!next.records.some((r) => r.id === fallback.id)) {
          const merged = upsertWorkspaceRecord(next, fallback);
          setWorkspaceRecords(merged.records);
          applyWorkspaceRecord(fallback);
        } else {
          skipPersistRef.current = true;
          applyWorkspaceRecord(fallback);
          saveWorkspaceState({ activeId: fallback.id, records: next.records });
          window.requestAnimationFrame(() => {
            skipPersistRef.current = false;
          });
        }
      }
    },
    [workspaceId, applyWorkspaceRecord]
  );

  const ensureEditableWorkspace = useCallback(() => {
    if (workspaceId && !isPptExampleId(workspaceId)) return workspaceId;
    const record: PptWorkspaceRecord = {
      ...createEmptyRecord(),
      title: title.trim() || "未命名演示文稿",
      subtitle,
      pages,
      style,
      slides: JSON.parse(JSON.stringify(slides)) as Slide[],
      detailedContent,
      withImages,
      updatedAt: Date.now()
    };
    const next = upsertWorkspaceRecord(loadWorkspaceState(), record);
    setWorkspaceRecords(next.records);
    setWorkspaceId(record.id);
    return record.id;
  }, [workspaceId, title, subtitle, pages, style, slides, detailedContent, withImages]);

  const theme: ThemeSpec = useMemo(
    () => THEMES.find((t) => t.name === normalizePptStyle(style)) ?? THEMES[0],
    [style]
  );
  const themeColor = theme.color;
  const isDark = theme.dark;
  const slideCanvasBg =
    theme.variant === "aurora"
      ? theme.bg
      : isDark
        ? `linear-gradient(145deg, ${theme.bg} 0%, ${theme.bgAlt} 55%, ${theme.bg} 100%)`
        : `linear-gradient(155deg, ${theme.bg} 0%, ${theme.bgAlt} 48%, #FFFFFF 100%)`;
  const textBase = isDark ? "text-slate-100" : "text-slate-900";
  const textMuted = isDark ? "text-slate-400" : "text-slate-500";
  const active = slides[activeIndex] || slides[0];
  const slideKind = useMemo(() => getSlideKind(activeIndex, active), [activeIndex, active]);
  const slideDensity = useMemo(() => getSlideDensity(active, slideKind), [active, slideKind]);
  const compact = useMemo(() => getSlideCompact(slideDensity), [slideDensity]);
  const materialLayouts = useMemo(
    () => recommendLayouts(active, activeIndex, slides.length),
    [active, activeIndex, slides.length]
  );
  const materialCharts = useMemo(() => recommendCharts(active), [active]);
  const materialImage = useMemo(() => recommendImageMaterial(active, title), [active, title]);
  const materialIcons = useMemo(() => recommendIconAccents(active), [active]);
  const canApplySlideImage = useMemo(
    () => canIllustrateSlide(activeIndex, active, slides.length),
    [active, activeIndex, slides.length]
  );
  const fitWatchKey = useMemo(
    () =>
      [
        activeIndex,
        slideKind,
        slideDensity,
        subtitle,
        active?.title,
        active?.content?.length ?? 0,
        active?.bullets?.length ?? 0,
        active?.image?.url ?? "",
        active?.bullets?.join("\n"),
      ].join("|"),
    [activeIndex, slideKind, slideDensity, subtitle, active]
  );

  const takeSnapshot = useCallback((): DeckSnapshot => {
    return {
      title,
      subtitle,
      slides: JSON.parse(JSON.stringify(slides)) as Slide[],
      activeIndex,
    };
  }, [title, subtitle, slides, activeIndex]);

  const applySnapshot = useCallback((snap: DeckSnapshot) => {
    setTitle(snap.title);
    setSubtitle(snap.subtitle);
    setSlides(snap.slides);
    setActiveIndex(snap.activeIndex);
  }, []);

  const pushHistory = useCallback(() => {
    historyRef.current.push(takeSnapshot());
    if (historyRef.current.length > 50) historyRef.current.shift();
    futureRef.current = [];
    setHistTick((n) => n + 1);
  }, [takeSnapshot]);

  /** 一次编辑会话只打一个撤销检查点（避免每个 Input onFocus 都深拷贝） */
  const ensureHistoryCheckpoint = useCallback(() => {
    if (editSessionRef.current) return;
    pushHistory();
    editSessionRef.current = true;
  }, [pushHistory]);
  const endEditSession = useCallback(() => {
    editSessionRef.current = false;
  }, []);

  const updateActiveSlide = useCallback(
    (patch: Partial<Slide>) => {
      ensureHistoryCheckpoint();
      setSlides((prev) => prev.map((s, i) => (i === activeIndex ? { ...s, ...patch } : s)));
    },
    [activeIndex, ensureHistoryCheckpoint]
  );

  const updateActiveBullet = useCallback(
    (bulletIndex: number, value: string) => {
      ensureHistoryCheckpoint();
      setSlides((prev) =>
        prev.map((s, i) => {
          if (i !== activeIndex) return s;
          const bullets = [...(s.bullets || [])];
          bullets[bulletIndex] = value;
          return { ...s, bullets };
        })
      );
    },
    [activeIndex, ensureHistoryCheckpoint]
  );

  const commitBulletKey = useCallback(
    (bulletIndex: number, e: KeyboardEvent<HTMLInputElement | HTMLTextAreaElement>) => {
      if (e.key === "Enter") {
        e.preventDefault();
        ensureHistoryCheckpoint();
        setSlides((prev) =>
          prev.map((s, i) => {
            if (i !== activeIndex) return s;
            const bullets = [...(s.bullets || [])];
            bullets.splice(bulletIndex + 1, 0, "新要点");
            return { ...s, bullets };
          })
        );
        return;
      }
      if (e.key === "Backspace") {
        let deleted = false;
        setSlides((prev) => {
          const curSlide = prev[activeIndex];
          if (!curSlide) return prev;
          const bullets = [...(curSlide.bullets || [])];
          const cur = bullets[bulletIndex] ?? "";
          if (cur !== "" || bullets.length <= 1) return prev;
          deleted = true;
          // 删除前写入检查点（用 prev，避免闭包旧值）
          if (!editSessionRef.current) {
            historyRef.current.push({
              title,
              subtitle,
              slides: JSON.parse(JSON.stringify(prev)) as Slide[],
              activeIndex,
            });
            if (historyRef.current.length > 50) historyRef.current.shift();
            futureRef.current = [];
            editSessionRef.current = true;
          }
          bullets.splice(bulletIndex, 1);
          return prev.map((s, i) => (i === activeIndex ? { ...s, bullets } : s));
        });
        if (deleted) {
          e.preventDefault();
          setHistTick((n) => n + 1);
        }
      }
    },
    [activeIndex, ensureHistoryCheckpoint, subtitle, title]
  );

  const canUndo = histTick >= 0 && historyRef.current.length > 0;
  const canRedo = histTick >= 0 && futureRef.current.length > 0;

  const onUndo = useCallback(() => {
    if (!historyRef.current.length) return;
    futureRef.current.push(takeSnapshot());
    const prev = historyRef.current.pop();
    if (prev) applySnapshot(prev);
    setHistTick((n) => n + 1);
  }, [applySnapshot, takeSnapshot]);

  const onRedo = useCallback(() => {
    if (!futureRef.current.length) return;
    historyRef.current.push(takeSnapshot());
    const next = futureRef.current.pop();
    if (next) applySnapshot(next);
    setHistTick((n) => n + 1);
  }, [applySnapshot, takeSnapshot]);

  const outlineText = useMemo(
    () =>
      slides
        .map((s, i) => {
          const bullets = (s.bullets || []).map((b) => `  - ${b}`).join("\n");
          const body = (s.content || "").trim();
          return body
            ? `${i + 1}. ${s.title}\n${bullets}\n  【正文】${body}`
            : `${i + 1}. ${s.title}\n${bullets}`;
        })
        .join("\n"),
    [slides]
  );

  const openOutlineEditor = useCallback(() => {
    setOutlineDraft(outlineText);
    setOutlineEditorOpen(true);
  }, [outlineText]);

  const applyOutlineEditor = useCallback(() => {
    const next = normalizeSlideLayouts(parseOutlineTextToSlides(outlineDraft, slides)) as Slide[];
    if (!next.length) {
      antMessage.warning("大纲为空，请至少保留一页（格式：1. 标题）");
      return;
    }
    pushHistory();
    editSessionRef.current = false;
    setSlides(next);
    setPages(next.length);
    setActiveIndex((i) => Math.min(i, next.length - 1));
    setOutlineEditorOpen(false);
    antMessage.success(`已更新大纲（共 ${next.length} 页）`);
  }, [outlineDraft, pushHistory, slides]);

  const generateActiveNotes = useCallback(async () => {
    const slide = slides[activeIndex];
    if (!slide) {
      antMessage.warning("请先选择一页幻灯片");
      return;
    }
    ensureEditableWorkspace();
    setNotesLoading(true);
    try {
      const data = await generatePptNotes({
        title: title.trim() || "未命名演示文稿",
        style,
        page: activeIndex + 1,
        total: Math.max(1, slides.length),
        slide_title: slide.title || "",
        bullets: slide.bullets || [],
        content: slide.content || ""
      });
      const notes = data.notes.slice(0, 500);
      pushHistory();
      editSessionRef.current = true;
      setSlides((prev) =>
        prev.map((s, i) => (i === activeIndex ? { ...s, notes } : s))
      );
      antMessage.success("已生成本页演讲备注");
    } catch (err) {
      antMessage.error(pptApiErrorMessage(err, "演讲备注生成失败"));
    } finally {
      setNotesLoading(false);
    }
  }, [activeIndex, ensureEditableWorkspace, pushHistory, slides, style, title]);

  const generateAllNotes = useCallback(async () => {
    if (!slides.length) {
      antMessage.warning("请先生成大纲");
      return;
    }
    ensureEditableWorkspace();
    setNotesLoading(true);
    pushHistory();
    editSessionRef.current = false;
    const deckTitle = title.trim() || "未命名演示文稿";
    const total = slides.length;
    let ok = 0;
    let fail = 0;
    const nextSlides = [...slides];
    const concurrency = 3;
    try {
      for (let start = 0; start < slides.length; start += concurrency) {
        const batch = slides.slice(start, start + concurrency);
        const results = await Promise.all(
          batch.map(async (slide, offset) => {
            const i = start + offset;
            if (!slide) return { i, ok: false as const };
            try {
              const data = await generatePptNotes({
                title: deckTitle,
                style,
                page: i + 1,
                total,
                slide_title: slide.title || "",
                bullets: slide.bullets || [],
                content: slide.content || ""
              });
              return { i, ok: true as const, notes: data.notes.slice(0, 500) };
            } catch {
              return { i, ok: false as const };
            }
          })
        );
        for (const row of results) {
          if (row.ok) {
            nextSlides[row.i] = { ...slides[row.i], notes: row.notes };
            ok += 1;
          } else {
            fail += 1;
          }
        }
      }
      setSlides(nextSlides);
      if (ok > 0) {
        antMessage.success(`已为 ${ok} 页生成演讲备注${fail > 0 ? `（${fail} 页失败）` : ""}`);
      } else {
        antMessage.error("全部页备注生成失败，请检查网络或 PPT 模型配置");
      }
    } finally {
      setNotesLoading(false);
    }
  }, [ensureEditableWorkspace, pushHistory, slides, style, title]);

  const applyMaterialLayout = useCallback(
    (layout: SlideLayoutKind) => {
      ensureEditableWorkspace();
      ensureHistoryCheckpoint();
      updateActiveSlide({ layout });
      antMessage.success(`已应用版式：${layout}`);
    },
    [ensureEditableWorkspace, ensureHistoryCheckpoint, updateActiveSlide]
  );

  const applyMaterialChart = useCallback(
    (kind: ChartKind) => {
      ensureEditableWorkspace();
      ensureHistoryCheckpoint();
      // 强制带上 kind，避免旧缓存/合并导致预览仍按柱状图渲染
      const chart = { ...buildSampleChart(kind, active), kind };
      updateActiveSlide({ layout: "chart", chart });
      const label =
        kind === "bar" ? "柱状图" : kind === "line" ? "折线图" : kind === "pie" ? "饼图" : "雷达图";
      antMessage.success(`已应用${label}`);
    },
    [active, ensureEditableWorkspace, ensureHistoryCheckpoint, updateActiveSlide]
  );

  const handleStaleSlideImage = useCallback(() => {
    if (!active?.image) return;
    updateActiveSlide({ image: undefined });
    antMessage.warning("配图文件已失效，请重新应用配图");
  }, [active?.image, updateActiveSlide]);

  const applyMaterialImage = useCallback(async () => {
    if (!active) {
      antMessage.warning("请先选择一页幻灯片");
      return;
    }
    if (!canApplySlideImage) {
      antMessage.info("封面、目录与结尾页不支持自动配图");
      return;
    }
    ensureEditableWorkspace();
    const prevImage = active.image;
    const excludeUrls = [
      prevImage?.remote_url,
      prevImage?.url,
      prevImage?.landing
    ].filter((u): u is string => Boolean(u));
    setMaterialImageLoading(true);
    try {
      const data = await illustratePptSlide({
        title,
        page: activeIndex + 1,
        style,
        slide: active,
        exclude_urls: excludeUrls,
        refresh: Boolean(prevImage?.url || prevImage?.filename)
      });
      const image = data.image;
      if (!image?.url && !image?.filename) {
        antMessage.warning(data.warning || "未匹配到新的配图，请稍后重试");
        return;
      }
      const normalizedUrl = image.url ? normalizeApiMediaUrl(image.url) : image.url;
      const nextImage = {
        ...image,
        url: normalizedUrl || (image.filename ? `/api/v1/ppt/image/${image.filename}` : image.url)
      };
      if (
        prevImage &&
        nextImage.url === prevImage.url &&
        nextImage.filename === prevImage.filename &&
        nextImage.remote_url &&
        nextImage.remote_url === prevImage.remote_url
      ) {
        antMessage.warning("未找到不同配图，请稍后再试");
        return;
      }
      ensureHistoryCheckpoint();
      updateActiveSlide({ image: nextImage });
      antMessage.success(prevImage?.url ? "已更换本页配图" : "已为本页应用推荐配图");
    } catch (e) {
      antMessage.error(pptApiErrorMessage(e, "配图失败，请稍后重试"));
    } finally {
      setMaterialImageLoading(false);
    }
  }, [
    active,
    activeIndex,
    canApplySlideImage,
    ensureEditableWorkspace,
    ensureHistoryCheckpoint,
    style,
    title,
    updateActiveSlide
  ]);

  useEffect(() => {
    void getPptConfig()
      .then((cfg) =>
        setPptModelLabel(
          cfg.ppt_llm_configured
            ? cfg.ppt_model_label || cfg.ppt_llm_model || "未配置"
            : "未配置 PPT 专用模型（将回退全局 LLM）"
        )
      )
      .catch(() => setPptModelLabel("无法读取模型配置"));
  }, []);

  // 恢复上次编辑的 PPT（示例模板单独存放，不自动加载）
  useEffect(() => {
    if (params.get("from") === "assistant") return;
    const ws = loadWorkspaceState();
    const initial = pickInitialRecord(ws);
    const records = ws.records.some((r) => r.id === initial.id)
      ? ws.records
      : [...ws.records, initial];
    const saved = saveWorkspaceState({ activeId: initial.id, records });
    setWorkspaceRecords(saved.records);
    skipPersistRef.current = true;
    applyWorkspaceRecord(initial);
    setWorkspaceReady(true);
    window.requestAnimationFrame(() => {
      skipPersistRef.current = false;
    });
  }, [params, applyWorkspaceRecord]);

  useEffect(() => {
    if (!workspaceReady || skipPersistRef.current || !workspaceId || isPptExampleId(workspaceId)) return;
    const timer = window.setTimeout(() => {
      persistCurrentWorkspace();
    }, 600);
    return () => window.clearTimeout(timer);
  }, [
    workspaceReady,
    workspaceId,
    title,
    subtitle,
    pages,
    style,
    slides,
    detailedContent,
    withImages,
    persistCurrentWorkspace
  ]);

  // 从 AI 助手带入主题 / 大纲 / 参考正文 / 已生成文件
  useEffect(() => {
    if (params.get("from") !== "assistant") return;
    const draft = consumePptDraft();
    if (!draft) return;
    setTitle(draft.title || title);
    if (draft.subtitle) setSubtitle(draft.subtitle);
    if (draft.pages) setPages(draft.pages);
    if (draft.style) setStyle(normalizePptStyle(draft.style));
    let nextSlides = slides;
    // 优先用助手已解析大纲，立刻替换默认 mock，避免标题变了预览仍是旧样例
    if (draft.slides?.length) {
      nextSlides = normalizeSlideLayouts(draft.slides) as Slide[];
      setSlides(nextSlides);
      setActiveIndex(0);
    }
    const importHint = draft.slides?.length
      ? "大纲已载入，可继续编辑后导出；或基于参考内容重新生成。"
      : draft.filename
        ? `已生成文件 ${draft.filename}，可直接下载；也可基于参考内容重新生成大纲。`
        : null;
    if (importHint) {
      notifyAssistantDraftImport(importHint, draft.filename || null);
    }
    const ref = (draft.reference_text || "").trim();
    skipPersistRef.current = true;
    const imported: PptWorkspaceRecord = {
      ...createEmptyRecord(),
      title: draft.title || title,
      subtitle: draft.subtitle || "",
      pages: draft.pages || pages,
      style: draft.style || style,
      slides: nextSlides,
      detailedContent,
      withImages,
      updatedAt: Date.now()
    };
    const importedWs = upsertWorkspaceRecord(loadWorkspaceState(), imported);
    setWorkspaceRecords(importedWs.records);
    setWorkspaceId(imported.id);
    setWorkspaceReady(true);
    window.requestAnimationFrame(() => {
      skipPersistRef.current = false;
    });
    // 已有完整大纲时不强制再调 LLM，避免覆盖用户刚带入的内容
    if (!ref || (draft.slides && draft.slides.length > 0)) return;
    let cancelled = false;
    const hideLoading = antMessage.loading("已从助手带入，正在生成大纲…", 0);
    (async () => {
      setOutlineLoadingFrom("toolbar");
      try {
        const data = await generatePptOutline({
          title: draft.title || title,
          pages: draft.pages || pages,
          style: draft.style || style,
          reference_text: ref,
          detail_level: detailedContent ? "detailed" : "brief",
        });
        if (cancelled) return;
        if (data.slides?.length) {
          setSlides(normalizeSlideLayouts(data.slides));
          setSubtitle(data.subtitle || subtitle);
          setActiveIndex(0);
          antMessage.success("已根据助手对话内容生成大纲");
        }
      } catch {
        if (!cancelled) antMessage.warning("根据助手内容生成大纲失败，可手动点击「生成大纲」");
      } finally {
        hideLoading();
        if (!cancelled) setOutlineLoadingFrom(null);
      }
    })();
    return () => {
      cancelled = true;
    };
    // 仅在带 from=assistant 进入时执行一次
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [params]);

  const onGenerateOutline = async (
    source: "toolbar" | "sidebar",
    options?: { forceDetailed?: boolean }
  ) => {
    const trimmed = title.trim();
    if (!trimmed) {
      antMessage.warning("请填写 PPT 主题");
      return;
    }
    if (trimmed.length < 2) {
      antMessage.warning("PPT 主题至少需要 2 个字符");
      return;
    }
    if (pages < 3 || pages > 30) {
      antMessage.warning("页数请设置在 3-30 页之间");
      return;
    }
    const useDetailed = options?.forceDetailed ?? detailedContent;
    ensureEditableWorkspace();
    setOutlineLoadingFrom(source);
    try {
      const data = await generatePptOutline({
        title,
        pages,
        style,
        detail_level: useDetailed ? "detailed" : "brief",
      });
      const next = normalizeSlideLayouts(data.slides?.length ? data.slides : slides).map((s, i) => ({
        ...s,
        notes: slides[i]?.notes || s.notes
      }));
      pushHistory();
      editSessionRef.current = false;
      setSlides(normalizeDeckSlides(next as Slide[]));
      setSubtitle(data.subtitle || subtitle);
      setActiveIndex(0);
      if (data.warning) antMessage.warning(`已使用降级大纲：${data.warning}`);
      else antMessage.success(useDetailed ? "已生成详细文稿（含每页正文）" : "大纲已生成");
    } catch (e) {
      antMessage.error(pptApiErrorMessage(e, "大纲生成失败，请检查网络或 LLM 配置"));
    } finally {
      setOutlineLoadingFrom(null);
    }
  };

  const onIllustrate = async () => {
    if (!slides.length) {
      antMessage.warning("请先生成大纲后再配图");
      return;
    }
    setIllustrateLoading(true);
    try {
      const data = await illustratePpt({
        title,
        style,
        slides,
        outline: { title, subtitle, slides },
      });
      const remote = data.slides?.length ? data.slides : [];
      pushHistory();
      editSessionRef.current = false;
      // 只合并配图字段，保留配图等待期间用户改过的标题/要点/正文/备注
      setSlides((prev) => {
        if (!remote.length) return prev;
        const len = Math.max(prev.length, remote.length);
        const merged: Slide[] = [];
        for (let i = 0; i < len; i++) {
          const local = prev[i];
          const rem = remote[i];
          if (local && rem) {
            merged.push(
              normalizeSlideImage({
                ...local,
                page: local.page ?? rem.page,
                image: rem.image ?? local.image,
              })
            );
          } else if (local) {
            merged.push(local);
          } else if (rem) {
            merged.push(rem);
          }
        }
        return merged;
      });
      const n = data.illustrated_count || 0;
      const webN = data.web_count ?? 0;
      const genN = data.generated_count ?? Math.max(0, n - webN);
      if (data.warning) {
        antMessage.warning(data.warning);
      }
      if (n > 0) {
        if (webN > 0 && genN > 0) {
          antMessage.success(`已配图 ${n} 页（联网 ${webN} / 本地插画 ${genN}）`);
        } else if (webN > 0) {
          antMessage.success(`已配图 ${n} 页（全部联网检索）`);
        } else {
          antMessage.success(`已配图 ${n} 页（本地插画，联网未命中）`);
        }
      } else if (!data.warning) {
        antMessage.info("当前页多为封面/目录/结尾，未配图");
      }
    } catch (e) {
      antMessage.error(pptApiErrorMessage(e, "自动配图失败，请稍后重试"));
    } finally {
      setIllustrateLoading(false);
    }
  };

  const onExport = async () => {
    setExportLoading(true);
    try {
      const data = await generatePpt({
        title,
        pages,
        style,
        outline: { title, subtitle, slides },
        with_images: withImages
      });
      const url = data.download_url || data.artifacts?.[0]?.url;
      const filename = data.filename || data.artifacts?.[0]?.name;
      if (data.warning) {
        antMessage.warning(`PPT 已生成，但部分备注可能未写入：${data.warning}`);
      }
      if (url && filename) {
        await downloadWithAuth(url, filename);
        if (!data.warning) antMessage.success("PPT 已生成，开始下载");
        useNotificationStore.getState().push({
          title: "PPT 已生成",
          desc: filename,
          kind: "ppt",
          link: "/ppt"
        });
      } else if (url) {
        window.open(url, "_blank");
        if (!data.warning) antMessage.success("PPT 已生成，开始下载");
      } else if (!data.warning) {
        antMessage.success("PPT 已生成");
      }
    } catch {
      antMessage.error("导出失败");
    } finally {
      setExportLoading(false);
    }
  };

  const rebuildCurrentSlide = useCallback(() => {
    const slide = slides[activeIndex];
    if (!slide) return;
    ensureHistoryCheckpoint();
    const kind = getSlideKind(activeIndex, slide);
    const raw = (slide.bullets || []).filter((b) => b.trim());
    let bullets = raw;
    let layout = slide.layout;
    let content = slide.content;

    if (kind === "timeline" || /路径|步骤|落地|实施|方法/.test(slide.title || "")) {
      layout = "timeline";
      bullets = raw.slice(0, 4).map((b, i) => {
        const p = parseTimelineStep(b, i);
        const titlePart = (p.title || "").slice(0, 12);
        const descPart = (p.desc || p.title || b).replace(p.title, "").trim() || (p.desc || "").slice(0, 36);
        // 若整段没有拆开，按冒号/逗号截断成长标题+短说明
        if (!p.desc && p.title.length > 14) {
          const sp = splitBullet(p.title);
          return `${p.num}｜${(sp.title || p.title).slice(0, 12)}｜${(sp.desc || p.title.slice(12)).slice(0, 40)}`;
        }
        return `${p.num}｜${titlePart || `步骤${i + 1}`}｜${(descPart || p.title).slice(0, 40)}`;
      });
      while (bullets.length < 4) {
        const i = bullets.length;
        bullets.push(`${String(i + 1).padStart(2, "0")}｜待补充｜请填写本步要点`);
      }
      // 针对「绿色转型 / 科技向善」实践路径页，给出更清晰默认结构
      if (/绿色转型|科技向善|实践路径/.test(slide.title || "") && raw.every((b) => b.length > 20 || !b.includes("｜"))) {
        bullets = [
          "01｜绿色转型｜加速能源清洁化与碳中和路径落地",
          "02｜科技向善｜数字智能赋能生态保护与灾害预警",
          "03｜规则协同｜对接巴黎协定与多边气候治理框架",
          "04｜共商共建｜推动南北合作与绿色金融机制创新"
        ];
        content =
          content ||
          "面对生态危机与技术变革的双重挑战，需以绿色转型与科技向善为双轮，在《巴黎协定》框架下推动全球协同行动。";
      }
    } else if (kind === "chart" || kind === "content" || kind === "card-grid") {
      if (kind === "card-grid" || (kind === "content" && raw.length <= 4 && !slide.content)) {
        layout = "card-grid";
      }
      bullets = raw.slice(0, 5).map((b) => softClampText(b, 28));
      if (content) content = softClampText(content, 160);
      // 无真实图表数据时，图表页退回内容版式，避免右侧空「数据趋势」挤占文字
      if (kind === "chart" && !slide.chart) {
        layout = "content";
      }
    }

    updateActiveSlide({ bullets, layout, content });
    antMessage.success("已重排本页版式与要点");
  }, [activeIndex, ensureHistoryCheckpoint, slides, updateActiveSlide]);

  const renderSlideStage = (editable: boolean, className: string, slideshow = false) => {
    const auroraSub = theme.variant === "aurora" ? "!text-[#00E5CC]" : slideInput(isDark);
    const canvasClass = slideshow
      ? "w-full h-full max-w-none rounded-none shadow-none"
      : className;
    const fitInSlot = canvasClass.includes("ppt-slide-canvas--fit");
    return (
      <div
        className={`ppt-slide-canvas overflow-hidden relative ${slideContentText(isDark)} ${canvasClass} ${
          slideshow || fitInSlot ? "" : "aspect-[16/9]"
        }`}
        style={{ background: slideCanvasBg }}
      >
        <SlideDecorLayers theme={theme} accent={themeColor} />
        <div className={`relative h-full flex flex-col overflow-hidden ${compact.canvasPad} ${slideKind === "cover" || slideKind === "closing" ? "pb-12" : ""}`}>
          <SlideCanvasFit watchKey={`${editable ? "edit" : "preview"}-${fitWatchKey}`}>
            {slideKind === "cover" ? (
              <div className="flex flex-col justify-center min-h-0">
                <div className="flex items-center gap-2 mb-4">
                  <span className="ppt-cover-logo" aria-hidden>🤖</span>
                  <div className={`text-xs tracking-[0.25em] font-semibold ${slideMutedText(isDark)}`}>AI AGENT OFFICE</div>
                </div>
                <SlideField
                  editable={editable}
                  multiline
                  value={active?.title || ""}
                  autoSize={{ minRows: 1, maxRows: 3 }}
                  className={`!font-bold !leading-snug !p-0 !max-w-3xl ${compact.title} ${slideInput(isDark)}`}
                  onBlur={endEditSession}
                  onChange={(v) => updateActiveSlide({ title: v })}
                />
                <SlideField
                  editable={editable}
                  value={subtitle}
                  className={`!mt-3 !p-0 ${compact.subtitle} ${auroraSub}`}
                  onBlur={endEditSession}
                  onChange={(v) => {
                    ensureHistoryCheckpoint();
                    setSubtitle(v);
                  }}
                />
                <div className="flex flex-wrap gap-3 mt-5">
                  {[UserOutlined, CalendarOutlined, HomeOutlined].map((Icon, i) => {
                    const text = active?.bullets?.[i] || "";
                    return (
                      <div
                        key={`cover-meta-${i}`}
                        className="ppt-cover-pill"
                        style={{ background: hexToRgba(theme.card, 0.78), borderColor: hexToRgba(themeColor, 0.25) }}
                      >
                        <Icon className="text-sm shrink-0" style={{ color: themeColor }} />
                        <SlideField
                          editable={editable}
                          value={text}
                          placeholder={["汇报人：Admin", "2026 / 08 / 21", "企业数字化专题"][i]}
                          className={`!p-0 !text-sm ${slideInput(isDark)}`}
                          onBlur={endEditSession}
                          onChange={(v) => {
                            const next = [...(active?.bullets || ["", "", ""])];
                            while (next.length < 3) next.push("");
                            next[i] = v;
                            updateActiveSlide({ bullets: next });
                          }}
                        />
                      </div>
                    );
                  })}
                </div>
              </div>
            ) : slideKind === "toc" ? (
              <div className="min-h-0 flex flex-col">
                <SlideField
                  editable={editable}
                  value={active?.title || "目录 CONTENTS"}
                  className={`!font-semibold !mb-4 !p-0 ${compact.title} ${slideInput(isDark)}`}
                  onBlur={endEditSession}
                  onChange={(v) => updateActiveSlide({ title: v })}
                />
                <div className={`grid grid-cols-2 flex-1 min-h-0 ${compact.tocGap}`}>
                  {(active?.bullets || []).slice(0, 8).map((b, i) => {
                    const { title: tocTitle, desc: tocDesc } = splitBullet(b);
                    return (
                      <div
                        key={`toc-b-${i}`}
                        className={`ppt-toc-card flex items-start gap-3 rounded-xl ${compact.bulletPad}`}
                        style={{ background: hexToRgba(theme.card, 0.88), borderColor: hexToRgba(themeColor, 0.15) }}
                      >
                        <span
                          className={`rounded-lg flex items-center justify-center font-bold shrink-0 text-white ${compact.tocNum}`}
                          style={{ background: themeColor }}
                        >
                          {String(i + 1).padStart(2, "0")}
                        </span>
                        <div className="min-w-0 flex-1">
                          <SlideField
                            editable={editable}
                            value={tocTitle}
                            className={`!p-0 !font-semibold !leading-snug ${compact.bullet} ${slideInput(isDark)}`}
                            onBlur={endEditSession}
                            onChange={(v) => updateActiveBullet(i, tocDesc ? `${v}：${tocDesc}` : v)}
                          />
                          {tocDesc ? (
                            <SlideField
                              editable={editable}
                              value={tocDesc}
                              className={`!p-0 !mt-0.5 !leading-snug ${compact.contentText} ${slideMutedText(isDark)} ${slideInput(isDark)}`}
                              onBlur={endEditSession}
                              onChange={(v) => updateActiveBullet(i, `${tocTitle}：${v}`)}
                            />
                          ) : null}
                        </div>
                      </div>
                    );
                  })}
                </div>
              </div>
            ) : slideKind === "kpi-trend" ? (
              <div className="min-h-0 flex flex-col">
                <SlideHeader
                  themeColor={themeColor}
                  icon="📈"
                  title={active?.title || ""}
                  subtitle={active?.content}
                  compact={compact}
                  isDark={isDark}
                  editable={editable}
                  onBlur={endEditSession}
                  onTitleChange={(v) => updateActiveSlide({ title: v })}
                />
                <div className="grid grid-cols-4 gap-2 mb-3 shrink-0">
                  {(active?.bullets || []).slice(0, 4).map((b, i) => {
                    const { value, title: kpiTitle, desc: kpiDesc } = parseKpiBullet(b);
                    return (
                      <div
                        key={`kpi-${i}`}
                        className="ppt-kpi-card rounded-xl p-2 text-center overflow-hidden"
                        style={{ background: hexToRgba(theme.card, 0.88) }}
                      >
                        <div className="text-xl font-bold truncate" style={{ color: themeColor }}>{value}</div>
                        <div className={`font-semibold line-clamp-2 ${compact.bullet} ${slideInput(isDark)}`}>{kpiTitle}</div>
                        <div className={`line-clamp-2 ${compact.contentText} ${slideMutedText(isDark)}`}>{kpiDesc}</div>
                      </div>
                    );
                  })}
                </div>
                <div className={`flex-1 min-h-0 overflow-hidden ${compact.bulletSpace}`}>
                  {(active?.bullets || []).slice(4).map((b, i) => {
                    const parsed = parseTimelineStep(b, i);
                    const idx = i + 4;
                    return (
                      <div
                        key={`kpi-sec-${idx}`}
                        className={`flex items-start gap-3 rounded-xl overflow-hidden ${compact.bulletPad}`}
                        style={{ background: hexToRgba(theme.card, 0.85) }}
                      >
                        <span
                          className={`rounded-lg flex items-center justify-center shrink-0 font-bold text-white ${compact.tocNum}`}
                          style={{ background: themeColor }}
                        >
                          {parsed.num}
                        </span>
                        <div className="min-w-0 flex-1 overflow-hidden">
                          <div className={`font-semibold line-clamp-1 ${compact.bullet} ${slideContentText(isDark)}`}>{parsed.title}</div>
                          <div className={`line-clamp-2 ${compact.contentText} ${slideMutedText(isDark)}`}>{parsed.desc}</div>
                        </div>
                      </div>
                    );
                  })}
                </div>
              </div>
            ) : slideKind === "card-grid" ? (
              <div className="min-h-0 flex flex-col">
                <SlideHeader
                  themeColor={themeColor}
                  icon="◆"
                  title={active?.title || ""}
                  compact={compact}
                  isDark={isDark}
                  editable={editable}
                  onBlur={endEditSession}
                  onTitleChange={(v) => updateActiveSlide({ title: v })}
                />
                <div className={`flex-1 min-h-0 grid grid-cols-2 ${compact.tocGap}`}>
                  {(active?.bullets || []).slice(0, 4).map((b, i) => {
                    const { title: cardTitle, desc: cardDesc } = splitBullet(b);
                    const accents = [themeColor, "#34D399", "#FB923C", themeColor];
                    return (
                      <div
                        key={`grid-${i}`}
                        className="ppt-card-grid-item rounded-xl overflow-hidden flex flex-col min-h-0"
                        style={{ background: hexToRgba(theme.card, 0.88) }}
                      >
                        <div className="h-1 shrink-0" style={{ background: accents[i % accents.length] }} />
                        <div className={`flex-1 p-3 ${compact.bulletPad}`}>
                          <SlideField
                            editable={editable}
                            value={cardTitle}
                            className={`!p-0 !font-semibold !mb-1.5 ${compact.bullet} ${slideInput(isDark)}`}
                            onBlur={endEditSession}
                            onChange={(v) => updateActiveBullet(i, cardDesc ? `${v}：${cardDesc}` : v)}
                          />
                          <SlideField
                            editable={editable}
                            multiline
                            value={cardDesc}
                            autoSize={{ minRows: 2, maxRows: 4 }}
                            className={`!p-0 !leading-snug ${compact.contentText} ${slideMutedText(isDark)} ${slideInput(isDark)}`}
                            onBlur={endEditSession}
                            onChange={(v) => updateActiveBullet(i, `${cardTitle}：${v}`)}
                          />
                        </div>
                      </div>
                    );
                  })}
                </div>
              </div>
            ) : slideKind === "layers" ? (
              <div className="min-h-0 flex flex-col">
                <SlideHeader
                  themeColor={themeColor}
                  icon="🏗"
                  title={active?.title || ""}
                  subtitle={active?.content}
                  compact={compact}
                  isDark={isDark}
                  editable={editable}
                  onBlur={endEditSession}
                  onTitleChange={(v) => updateActiveSlide({ title: v })}
                />
                <div className="flex-1 min-h-0 flex items-stretch gap-2">
                  {(active?.bullets || []).slice(0, 3).map((b, i) => {
                    const pipes = parsePipeBullet(b);
                    let layerTitle = "";
                    let items: string[] = [];
                    if (pipes.length >= 2) {
                      layerTitle = pipes[0];
                      items = pipes.slice(1);
                    } else {
                      const split = splitBullet(b);
                      layerTitle = split.title;
                      items = split.desc
                        ? split.desc.split(/[、，,；;]/).map((s) => s.trim()).filter(Boolean).slice(0, 4)
                        : [];
                    }
                    const layerIcons = ["🗄", "🧠", "🚀"];
                    return (
                      <div key={`layer-${i}`} className="flex items-stretch flex-1 min-w-0">
                        <div
                          className="flex-1 rounded-xl p-2.5 flex flex-col min-h-0 overflow-hidden"
                          style={{ background: hexToRgba(theme.card, 0.88) }}
                        >
                          <div
                            className="w-10 h-10 rounded-lg flex items-center justify-center text-lg mb-2 shrink-0"
                            style={{ background: themeColor }}
                          >
                            {layerIcons[i]}
                          </div>
                          <div className={`font-bold mb-2 line-clamp-1 ${compact.bullet} ${slideInput(isDark)}`}>{layerTitle}</div>
                          <div className={`flex-1 overflow-hidden ${compact.bulletSpace}`}>
                            {items.map((item, j) => (
                              <div
                                key={`layer-item-${i}-${j}`}
                                className={`rounded-lg px-2 py-1.5 line-clamp-2 ${compact.contentText}`}
                                style={{ background: hexToRgba(theme.bg, 0.5) }}
                              >
                                {item}
                              </div>
                            ))}
                          </div>
                        </div>
                        {i < 2 ? (
                          <div className="flex items-center px-0.5 shrink-0" style={{ color: themeColor }}>
                            <RightOutlined />
                          </div>
                        ) : null}
                      </div>
                    );
                  })}
                </div>
              </div>
            ) : slideKind === "timeline" ? (
              <div className="min-h-0 flex flex-col gap-2">
                <SlideHeader
                  themeColor={themeColor}
                  icon="📋"
                  title={active?.title || ""}
                  compact={compact}
                  isDark={isDark}
                  editable={editable}
                  onBlur={endEditSession}
                  onTitleChange={(v) => updateActiveSlide({ title: v })}
                />
                <div
                  className={`shrink-0 grid gap-2 ${
                    active?.content?.trim() ? "grid-cols-4" : "grid-cols-2"
                  }`}
                >
                  {(active?.bullets || []).slice(0, 4).map((b, i) => {
                    const { num, title: stepTitle, desc: stepDesc } = parseTimelineStep(b, i);
                    const colors = [themeColor, "#34D399", "#FB923C", "#60A5FA"];
                    const hasFooter = Boolean(active?.content?.trim());
                    return (
                      <div
                        key={`step-${i}`}
                        className={`rounded-xl flex min-h-0 ${
                          hasFooter ? "flex-col items-center text-center p-2 gap-1.5" : "gap-2.5 p-3"
                        }`}
                        style={{ background: hexToRgba(theme.card, 0.88) }}
                      >
                        <span
                          className={`rounded-full flex items-center justify-center font-bold text-white shrink-0 ${
                            hasFooter ? "w-7 h-7 text-[10px]" : "w-9 h-9 text-xs"
                          }`}
                          style={{ background: colors[i % colors.length] }}
                        >
                          {num}
                        </span>
                        <div className={`min-w-0 ${hasFooter ? "w-full" : "flex-1"}`}>
                          <SlideField
                            editable={editable}
                            value={stepTitle}
                            className={`!p-0 !font-semibold !leading-snug ${
                              hasFooter ? "text-xs line-clamp-1" : `line-clamp-2 ${compact.bullet}`
                            } ${slideInput(isDark)}`}
                            onBlur={endEditSession}
                            onChange={(v) =>
                              updateActiveBullet(i, stepDesc ? `${num}｜${v}｜${stepDesc}` : `${num}｜${v}`)
                            }
                          />
                          {stepDesc ? (
                            <SlideField
                              editable={editable}
                              multiline
                              value={stepDesc}
                              autoSize={{ minRows: 1, maxRows: hasFooter ? 2 : 3 }}
                              className={`!p-0 !leading-snug ${
                                hasFooter
                                  ? "text-[10px] mt-0.5 line-clamp-2"
                                  : `!mt-1 line-clamp-3 ${compact.contentText} ${slideMutedText(isDark)}`
                              } ${slideInput(isDark)}`}
                              onBlur={endEditSession}
                              onChange={(v) => updateActiveBullet(i, `${num}｜${stepTitle}｜${v}`)}
                            />
                          ) : null}
                        </div>
                      </div>
                    );
                  })}
                </div>
                {active?.content?.trim() ? (
                  <div
                    className="rounded-xl px-3 py-2 leading-relaxed whitespace-pre-wrap break-words text-[11px]"
                    style={{ background: hexToRgba(theme.card, 0.75), color: isDark ? "rgba(255,255,255,0.82)" : undefined }}
                  >
                    <SlideField
                      editable={editable}
                      multiline
                      value={active.content}
                      autoSize={{ minRows: 2, maxRows: 8 }}
                      className={`!p-0 !leading-relaxed !text-[11px] ${slideMutedText(isDark)} ${slideInput(isDark)}`}
                      onBlur={endEditSession}
                      onChange={(v) => updateActiveSlide({ content: v })}
                    />
                  </div>
                ) : null}
              </div>
            ) : slideKind === "comparison" ? (
              <div className="min-h-0 flex flex-col">
                <SlideHeader
                  themeColor={themeColor}
                  icon="⚖"
                  title={active?.title || ""}
                  compact={compact}
                  isDark={isDark}
                  editable={editable}
                  onBlur={endEditSession}
                  onTitleChange={(v) => updateActiveSlide({ title: v })}
                />
                <div className={`flex-1 min-h-0 grid grid-cols-2 ${compact.tocGap}`}>
                  {(() => {
                    const left: { cat: string; desc: string; idx: number; side: string }[] = [];
                    const right: { cat: string; desc: string; idx: number; side: string }[] = [];
                    (active?.bullets || []).forEach((b, i) => {
                      const parts = parsePipeBullet(b);
                      if (parts[0] === "价值" && parts.length >= 3) {
                        left.push({ cat: parts[1], desc: parts[2], idx: i, side: "价值" });
                      } else if (parts[0] === "风险" && parts.length >= 3) {
                        right.push({ cat: parts[1], desc: parts[2], idx: i, side: "风险" });
                      } else if (/价值|效率|质量|体验|创新/.test(b)) {
                        const { title, desc } = splitBullet(b);
                        left.push({ cat: title, desc, idx: i, side: "价值" });
                      } else {
                        const { title, desc } = splitBullet(b);
                        right.push({ cat: title, desc, idx: i, side: "风险" });
                      }
                    });
                    const renderSide = (
                      label: string,
                      items: { cat: string; desc: string; idx: number; side: string }[],
                      accent: string
                    ) => (
                      <div className="rounded-xl p-3 flex flex-col min-h-0" style={{ background: hexToRgba(theme.card, 0.88) }}>
                        <div className="text-sm font-semibold mb-2 shrink-0" style={{ color: accent }}>{label}</div>
                        <div className={`flex-1 overflow-auto ${compact.bulletSpace}`}>
                          {items.map(({ cat, desc, idx, side }) => (
                            <div key={`comp-${idx}`} className="rounded-lg p-2.5" style={{ background: hexToRgba(theme.bg, 0.45) }}>
                              <div className="font-semibold text-sm mb-0.5" style={{ color: accent }}>{cat}</div>
                              <SlideField
                                editable={editable}
                                multiline
                                value={desc}
                                autoSize={{ minRows: 1, maxRows: 3 }}
                                className={`!p-0 !leading-snug ${compact.contentText} ${slideMutedText(isDark)} ${slideInput(isDark)}`}
                                onBlur={endEditSession}
                                onChange={(v) => updateActiveBullet(idx, `${side}｜${cat}｜${v}`)}
                              />
                            </div>
                          ))}
                        </div>
                      </div>
                    );
                    return (
                      <>
                        {renderSide("可量化价值", left, "#34D399")}
                        {renderSide("风险与治理", right, "#FB923C")}
                      </>
                    );
                  })()}
                </div>
              </div>
            ) : slideKind === "chart" ? (
              <div className="flex flex-col gap-2">
                <div className={`flex items-center gap-2 ${compact.headerMb}`}>
                  <span
                    className={`rounded-xl flex items-center justify-center shrink-0 text-white ${compact.headerIcon}`}
                    style={{ background: themeColor }}
                  >
                    ◆
                  </span>
                  <SlideField
                    editable={editable}
                    value={active?.title || ""}
                    className={`!flex-1 !font-semibold !p-0 ${compact.title} ${slideInput(isDark)}`}
                    onBlur={endEditSession}
                    onChange={(v) => updateActiveSlide({ title: v })}
                  />
                </div>
                <div className={`flex gap-2 ${active?.chart ? "" : "flex-col"}`}>
                  <div className={`flex flex-col gap-2 min-w-0 ${active?.chart ? "w-[52%]" : "w-full"}`}>
                    <div className={compact.bulletSpace}>
                      {(active?.bullets || []).slice(0, 5).map((b, i) => (
                        <div
                          key={`chart-b-${i}`}
                          className={`flex items-start gap-2 rounded-lg ${compact.bulletPad}`}
                          style={{ background: hexToRgba(theme.card, 0.85) }}
                        >
                          <span
                            className="rounded-lg flex items-center justify-center shrink-0 text-white text-xs"
                            style={{ background: themeColor, width: 20, height: 20 }}
                          >
                            ●
                          </span>
                          <SlideField
                            editable={editable}
                            multiline
                            value={b}
                            autoSize={{ minRows: 1, maxRows: 3 }}
                            className={`!flex-1 !p-0 !leading-snug break-words ${compact.bullet} ${slideInput(isDark)}`}
                            onBlur={endEditSession}
                            onChange={(v) => updateActiveBullet(i, v)}
                            onKeyDown={(e) => commitBulletKey(i, e)}
                          />
                        </div>
                      ))}
                    </div>
                    {active?.content ? (
                      <div
                        className={`rounded-lg px-3 py-2 leading-relaxed whitespace-pre-wrap break-words ${compact.contentText} ${slideContentText(isDark)}`}
                        style={{ background: hexToRgba(theme.card, 0.75) }}
                      >
                        <SlideField
                          editable={editable}
                          multiline
                          value={active.content}
                          autoSize={{ minRows: 2, maxRows: 10 }}
                          className={`!p-0 !leading-relaxed break-words ${compact.contentText} ${slideInput(isDark)}`}
                          onBlur={endEditSession}
                          onChange={(v) => updateActiveSlide({ content: v })}
                        />
                      </div>
                    ) : null}
                  </div>
                  {active?.chart ? (
                    <div className="flex-1 rounded-xl p-3 flex flex-col min-h-[160px]" style={{ background: hexToRgba(theme.card, 0.85) }}>
                      <div className="text-sm font-semibold mb-2 text-center" style={{ color: "#E8F0FA" }}>
                        {active.chart.title || "数据趋势"}
                      </div>
                      <SlideChartPreview
                        key={`chart-${active.chart.kind || "bar"}-${activeIndex}`}
                        chart={active.chart}
                        accent={themeColor}
                      />
                    </div>
                  ) : null}
                </div>
              </div>
            ) : slideKind === "closing" ? (
              <div className="min-h-0 flex flex-col justify-center items-center text-center">
                <SlideField
                  editable={editable}
                  multiline
                  value={active?.title || ""}
                  autoSize={{ minRows: 1, maxRows: 2 }}
                  className={`!font-bold !p-0 !text-center ${compact.title} ${slideInput(isDark)}`}
                  onBlur={endEditSession}
                  onChange={(v) => updateActiveSlide({ title: v })}
                />
                {active?.content ? (
                  <div className={`mt-3 max-w-2xl ${compact.subtitle} ${slideMutedText(isDark)}`}>{active.content}</div>
                ) : null}
                <div className="mt-5 grid grid-cols-3 gap-3 w-full max-w-3xl">
                  {(active?.bullets || []).slice(0, 3).map((b, i) => {
                    const { title: cardTitle, desc: cardDesc } = splitBullet(b);
                    const icons = ["💡", "⚙", "🚀"];
                    return (
                      <div
                        key={`close-card-${i}`}
                        className="rounded-xl p-3 text-center"
                        style={{ background: hexToRgba(theme.card, 0.88) }}
                      >
                        <div
                          className="w-10 h-10 mx-auto rounded-lg flex items-center justify-center text-lg mb-2"
                          style={{ background: themeColor }}
                        >
                          {icons[i]}
                        </div>
                        <div className={`font-semibold ${compact.bullet} ${slideInput(isDark)}`}>{cardTitle}</div>
                        <div className={`mt-1 ${compact.contentText} ${slideMutedText(isDark)}`}>{cardDesc}</div>
                      </div>
                    );
                  })}
                </div>
              </div>
            ) : slideKind === "summary" ? (
              <div className="min-h-0 flex flex-col justify-center items-center text-center">
                <SlideField
                  editable={editable}
                  value={active?.title || ""}
                  className={`!font-bold !p-0 !text-center mb-5 ${compact.title} ${slideInput(isDark)}`}
                  onBlur={endEditSession}
                  onChange={(v) => updateActiveSlide({ title: v })}
                />
                <div className="grid grid-cols-3 gap-3 w-full max-w-3xl">
                  {(active?.bullets || []).slice(0, 3).map((b, i) => (
                    <div
                      key={`sum-${i}`}
                      className="rounded-xl p-4 text-center"
                      style={{ background: hexToRgba(theme.card, 0.88) }}
                    >
                      <div className="text-3xl font-bold mb-2" style={{ color: themeColor }}>
                        {String(i + 1).padStart(2, "0")}
                      </div>
                      <SlideField
                        editable={editable}
                        multiline
                        value={b}
                        autoSize={{ minRows: 2, maxRows: 4 }}
                        className={`!p-0 !text-center ${compact.bullet} ${slideInput(isDark)}`}
                        onBlur={endEditSession}
                        onChange={(v) => updateActiveBullet(i, v)}
                      />
                    </div>
                  ))}
                </div>
              </div>
            ) : (
              <div className={`flex gap-2 ${active?.image?.url ? "flex-row" : "flex-col"}`}>
                <div className={`min-w-0 flex flex-col gap-2 ${active?.image?.url ? "flex-1" : "w-full"}`}>
                  <div className={`flex items-center gap-2 ${compact.headerMb}`}>
                    <span
                      className={`rounded-xl flex items-center justify-center shrink-0 text-white ${compact.headerIcon}`}
                      style={{ background: themeColor }}
                    >
                      ◆
                    </span>
                    <SlideField
                      editable={editable}
                      value={active?.title || ""}
                      className={`!flex-1 !font-semibold !p-0 ${compact.title} ${slideInput(isDark)}`}
                      onBlur={endEditSession}
                      onChange={(v) => updateActiveSlide({ title: v })}
                    />
                  </div>
                  <div className={compact.bulletSpace}>
                    {(active?.bullets || []).slice(0, 6).map((b, i) => (
                      <div
                        key={`body-b-${i}`}
                        className={`flex items-start gap-2 rounded-lg ${compact.bulletPad}`}
                        style={{ background: hexToRgba(theme.card, 0.85) }}
                      >
                        <span
                          className={`rounded-lg flex items-center justify-center shrink-0 text-white ${compact.icon}`}
                          style={{ background: themeColor }}
                        >
                          ●
                        </span>
                        <SlideField
                          editable={editable}
                          multiline
                          value={b}
                          autoSize={{ minRows: 1, maxRows: 3 }}
                          className={`!flex-1 !p-0 !leading-snug break-words ${compact.bullet} ${slideInput(isDark)}`}
                          onBlur={endEditSession}
                          onChange={(v) => updateActiveBullet(i, v)}
                          onKeyDown={(e) => commitBulletKey(i, e)}
                        />
                      </div>
                    ))}
                  </div>
                  {active?.content ? (
                    <div
                      className={`rounded-lg px-3 py-2 leading-relaxed whitespace-pre-wrap break-words ${compact.contentText} ${slideContentText(isDark)}`}
                      style={{ background: hexToRgba(theme.card, 0.75) }}
                    >
                      <SlideField
                        editable={editable}
                        multiline
                        value={active.content}
                        autoSize={{ minRows: 2, maxRows: 12 }}
                        className={`!p-0 !leading-relaxed break-words ${compact.contentText} ${slideInput(isDark)}`}
                        onBlur={endEditSession}
                        onChange={(v) => updateActiveSlide({ content: v })}
                      />
                    </div>
                  ) : null}
                </div>
                {active?.image?.url ? (
                  <div className="w-[32%] shrink-0 flex flex-col gap-1">
                    <AuthImage
                      src={active.image.url}
                      className="w-full max-h-[220px] object-contain rounded-lg border border-white/10"
                      alt={active.image.keyword || active.title}
                    />
                    {active.image.keyword ? (
                      <div className={`text-[10px] truncate ${slideMutedText(isDark)}`}>
                        配图 · {active.image.keyword}
                        {active.image.source === "web"
                          ? ` · 联网${active.image.provider ? `/${active.image.provider}` : ""}`
                          : " · 本页插画"}
                      </div>
                    ) : null}
                  </div>
                ) : null}
              </div>
            )}
          </SlideCanvasFit>
          {slideKind === "cover" || slideKind === "closing" ? (
            <div
              className="absolute left-0 right-0 bottom-0 h-10 flex items-center justify-center px-10 text-xs font-medium text-white"
              style={{ background: themeColor }}
            >
              {slideKind === "cover"
                ? "AI Agent 智能自动化办公系统 · 自动生成"
                : "谢谢 · 欢迎交流讨论"}
            </div>
          ) : null}
        </div>
      </div>
    );
  };

  return (
    <div className="ppt-page-root h-full max-h-full min-h-0 flex flex-col bg-[#eef2f8] overflow-hidden">
      <div className="bg-white border-b border-[#e8eef7] px-4 py-3 flex flex-col gap-3 shrink-0">
        <div className="flex flex-wrap items-center gap-x-4 gap-y-2">
          <div className="flex items-center gap-2 min-w-[280px] flex-1">
            <span className="text-xs text-slate-400 shrink-0">PPT 主题</span>
            <Input data-coach="ppt-topic"
              value={title}
              onBlur={endEditSession}
              onChange={(e) => {
                ensureHistoryCheckpoint();
                setTitle(e.target.value);
              }}
              className="!min-w-0 flex-1"
            />
          </div>
          <div className="flex items-center gap-2 shrink-0">
            <span className="text-xs text-slate-400">页数</span>
            <InputNumber min={3} max={30} value={pages} onChange={(v) => setPages(Number(v) || 8)} />
          </div>
          <div className="flex items-center gap-2 shrink-0">
            <span className="text-xs text-slate-400">演示风格</span>
            <Select
              value={style}
              onChange={setStyle}
              className="!w-36"
              options={THEMES.map((t) => ({ value: t.name, label: t.name }))}
            />
          </div>
          <div className="flex items-center gap-2 shrink-0">
            <span className="text-xs text-slate-400">详细长文</span>
            <Switch
              checked={detailedContent}
              onChange={setDetailedContent}
              checkedChildren="开"
              unCheckedChildren="关"
            />
          </div>
          <div className="flex items-center gap-2 shrink-0">
            <span className="text-xs text-slate-400">自动配图</span>
            <Switch
              checked={withImages}
              onChange={setWithImages}
              checkedChildren="开"
              unCheckedChildren="关"
            />
          </div>
        </div>
        <div className="flex flex-wrap items-center gap-x-3 gap-y-2">
          <div className="flex items-start gap-2 min-w-0 flex-1">
            <span className="text-xs text-slate-400 shrink-0 pt-0.5">大纲模型</span>
            <span className="text-xs text-slate-600 leading-5 break-all">{pptModelLabel}</span>
          </div>
          <div className="flex flex-wrap gap-2 shrink-0">
            <Button data-coach="ppt-outline"
              loading={outlineLoadingFrom === "toolbar"}
              className="min-w-[128px]"
              onClick={() => void onGenerateOutline("toolbar")}
            >
              {detailedContent ? "生成详细文稿" : "生成大纲"}
            </Button>
            <Button loading={illustrateLoading} onClick={() => void onIllustrate()}>
              自动配图
            </Button>
            <Button data-coach="ppt-export" type="primary" loading={exportLoading} onClick={() => void onExport()}>
              导出 PPT
            </Button>
          </div>
        </div>
      </div>

      {isPptExampleId(workspaceId) && (
        <div className="mx-4 mt-3 shrink-0 rounded-xl border border-[#e8eef7] bg-[#f7f9fc] px-4 py-2.5 text-sm text-slate-600">
          当前为<strong className="font-medium text-slate-800">参考示例</strong>，仅供查看。如需编辑请点右侧「+ 新建」，或点击「生成大纲」自动另存为你的 PPT。
        </div>
      )}

      <div className="flex-1 min-h-0 flex overflow-hidden">
        <div className="w-[168px] shrink-0 bg-white border-r border-[#e8eef7] flex flex-col min-h-0">
          <div className="p-3 pb-2 shrink-0">
            <Button block icon={<PlusOutlined />} size="small" onClick={() => {
              pushHistory();
              setSlides([...slides, { title: `新页面 ${slides.length + 1}`, bullets: ["请编辑要点"] }]);
            }}>
              新建
            </Button>
          </div>
          <div className="ppt-thumb-list flex-1 min-h-0 px-3">
            <div className="space-y-2 pb-2">
              {slides.map((s, idx) => (
                <button
                  key={`${s.title}-${idx}`}
                  type="button"
                  onClick={() => setActiveIndex(idx)}
                  className={`w-full rounded-lg border p-2 text-left ${
                    activeIndex === idx ? `border-[${theme.color}] ring-1 ring-[${theme.color}]/30` : "border-[#e8eef7]"
                  }`}
                >
                  <div
                    className={`h-16 rounded-md mb-1.5 flex items-end p-1.5 text-[10px] font-medium relative overflow-hidden ${slideContentText(isDark)}`}
                    style={{ background: slideCanvasBg }}
                  >
                    {s.image?.url ? (
                      <AuthImage
                        src={s.image.url}
                        className="absolute inset-0 w-full h-full object-cover opacity-50"
                        alt=""
                      />
                    ) : null}
                    <span className="relative z-[1]">{s.title.slice(0, 12)}</span>
                  </div>
                  <div className="text-[11px] text-slate-500">第 {idx + 1} 页</div>
                </button>
              ))}
            </div>
          </div>
          <div className="text-[11px] text-slate-400 py-2 px-3 text-center border-t border-[#eef2f8] shrink-0">
            共 {slides.length} 页
          </div>
        </div>

        <div className="flex-1 min-w-0 min-h-0 p-4 flex flex-col overflow-hidden">
          <div className="bg-white rounded-xl border border-[#e8eef7] shadow-sm p-3 mb-3 flex items-center gap-2 shrink-0">
            <Button size="small" onClick={() => {
              ensureHistoryCheckpoint();
              const newSlide: Slide = { title: "新页面", bullets: ["要点一"], layout: "content" };
              const next = [...slides.slice(0, activeIndex + 1), newSlide, ...slides.slice(activeIndex + 1)];
              setSlides(next);
              setActiveIndex(activeIndex + 1);
            }}>
              添加一页
            </Button>
            <Select
              size="small"
              className="!w-28"
              value={active?.layout || "content"}
              options={[
                { value: "content", label: "内容" },
                { value: "toc", label: "目录" },
                { value: "card-grid", label: "卡片" },
                { value: "kpi-trend", label: "指标" },
                { value: "layers", label: "架构" },
                { value: "timeline", label: "步骤" },
                { value: "comparison", label: "对比" },
                { value: "chart", label: "图表" },
                { value: "summary", label: "总结" },
                { value: "closing", label: "结尾" }
              ]}
              onChange={(value) => {
                ensureHistoryCheckpoint();
                const next = slides.map((s, i) => i === activeIndex ? { ...s, layout: value as Slide["layout"] } : s);
                setSlides(next);
              }}
            />
            <Button size="small" onClick={rebuildCurrentSlide} title="按当前版式重排本页要点，修复重叠错乱">
              重排本页
            </Button>
            <span className="text-xs text-slate-400 ml-3">第 {activeIndex + 1} / {Math.max(slides.length, 1)} 页</span>
            <div className="ml-auto flex gap-1">
              <Button size="small" icon={<UndoOutlined />} disabled={!canUndo} onClick={onUndo} title="撤销" />
              <Button size="small" icon={<RedoOutlined />} disabled={!canRedo} onClick={onRedo} title="重做" />
              <Button
                size="small"
                type="primary"
                icon={<PlayCircleOutlined />}
                onClick={() => setPlaying(true)}
              >
                放映
              </Button>
            </div>
          </div>

          <div className="ppt-preview-slot flex-1 min-h-0 w-full max-w-[920px] mx-auto">
            {renderSlideStage(true, "ppt-slide-canvas--fit w-full rounded-none shadow-lg")}
          </div>

          <div className="mt-3 grid grid-cols-2 gap-3 max-w-[920px] mx-auto shrink-0">
            <div className="bg-white rounded-xl border border-[#e8eef7] p-3">
              <div className="text-sm font-medium mb-2">智能版式推荐</div>
              <div className="flex gap-2 overflow-x-auto">
                {materialLayouts.slice(0, 4).map((l) => (
                  <button
                    key={l.layout}
                    type="button"
                    title={l.reason}
                    onClick={() => applyMaterialLayout(l.layout)}
                    className={`min-w-[88px] h-14 rounded-md border text-[11px] flex flex-col items-center justify-center px-1 transition-colors ${
                      active?.layout === l.layout
                        ? "border-[#246BFE] bg-[#f0f6ff] text-[#246BFE]"
                        : "bg-[#f3f6fb] border-[#e8eef7] text-slate-500 hover:border-[#246BFE]/40"
                    }`}
                  >
                    <span className="font-medium">{l.label}</span>
                  </button>
                ))}
              </div>
            </div>
            <div className="bg-white rounded-xl border border-[#e8eef7] p-3">
              <div className="text-sm font-medium mb-2">图表推荐</div>
              <div className="flex gap-2">
                {materialCharts.slice(0, 4).map((c) => {
                  const Icon =
                    c.kind === "bar"
                      ? BarChartOutlined
                      : c.kind === "line"
                        ? LineChartOutlined
                        : c.kind === "pie"
                          ? PieChartOutlined
                          : RadarChartOutlined;
                  return (
                    <button
                      key={c.kind}
                      type="button"
                      title={c.reason}
                      onClick={() => applyMaterialChart(c.kind)}
                      className="flex-1 min-w-0 h-14 rounded-md border border-[#e8eef7] bg-[#f3f6fb] text-slate-500 hover:border-[#246BFE]/40 hover:text-[#246BFE] flex flex-col items-center justify-center gap-0.5"
                    >
                      <Icon className="text-lg" />
                      <span className="text-[10px]">{c.label}</span>
                    </button>
                  );
                })}
              </div>
            </div>
          </div>
        </div>

        <aside className="w-[300px] shrink-0 bg-white border-l border-[#e8eef7] flex flex-col min-h-0 overflow-hidden">
          <div className="shrink-0 px-3 pt-3 pb-2 border-b border-[#eef2f8]">
            <div className="flex items-center justify-between mb-2">
              <div className="text-sm font-semibold text-slate-800">生成记录</div>
              <Button size="small" type="link" className="!px-0" onClick={createNewDeck}>
                + 新建
              </Button>
            </div>
            <div className="ppt-thumb-list max-h-36 space-y-1 pr-1">
              {[...workspaceRecords]
                .sort((a, b) => {
                  if (a.isExample) return 1;
                  if (b.isExample) return -1;
                  return b.updatedAt - a.updatedAt;
                })
                .map((rec) => {
                  const active = rec.id === workspaceId;
                  return (
                    <div
                      key={rec.id}
                      className={`group flex items-center gap-1 rounded-lg border px-2 py-1.5 ${
                        active ? "border-[#246BFE] bg-[#f0f6ff]" : "border-[#e8eef7] hover:bg-[#f7f9fc]"
                      }`}
                    >
                      <button
                        type="button"
                        className="flex-1 min-w-0 text-left"
                        onClick={() => switchWorkspaceRecord(rec.id)}
                      >
                        <div className="text-xs font-medium text-slate-800 truncate">
                          {rec.isExample
                            ? rec.exampleLabel || `📘 ${rec.title || "参考示例"}`
                            : rec.title || "未命名演示文稿"}
                        </div>
                        <div className="text-[10px] text-slate-400 truncate">
                          {formatRecordTime(rec.updatedAt)} · {rec.slides.length} 页
                          {rec.isExample ? " · 仅查看" : ""}
                        </div>
                      </button>
                      {!rec.isExample ? (
                        <button
                          type="button"
                          className="opacity-0 group-hover:opacity-100 text-slate-400 hover:text-red-500 p-1"
                          aria-label="删除记录"
                          onClick={(e) => {
                            e.stopPropagation();
                            deleteWorkspaceRecord(rec.id);
                          }}
                        >
                          <DeleteOutlined className="text-xs" />
                        </button>
                      ) : null}
                    </div>
                  );
                })}
            </div>
          </div>
          <div className="flex-1 min-h-0 overflow-auto">
          <div className="px-3 pt-3 flex gap-2 border-b border-[#eef2f8]">
            <button
              type="button"
              onClick={() => setRightPanelTab("ai")}
              className={`px-3 py-2 text-sm border-b-2 ${
                rightPanelTab === "ai"
                  ? "font-semibold text-[#246BFE] border-[#246BFE]"
                  : "text-slate-400 border-transparent hover:text-slate-600"
              }`}
            >
              AI 智能建议
            </button>
            <button
              type="button"
              onClick={() => setRightPanelTab("materials")}
              className={`px-3 py-2 text-sm border-b-2 ${
                rightPanelTab === "materials"
                  ? "font-semibold text-[#246BFE] border-[#246BFE]"
                  : "text-slate-400 border-transparent hover:text-slate-600"
              }`}
            >
              素材推荐
            </button>
          </div>

          {rightPanelTab === "ai" ? (
          <div className="p-3 space-y-2">
            <div className="rounded-lg bg-[#f7f9fc] border border-[#eef2f8] p-2.5 text-xs text-slate-600 leading-relaxed">
              {detailedContent
                ? "已开启「详细长文」：点击「生成详细文稿」后，每页会同时生成要点 + 论述正文，可直接导出。"
                : "当前为精简大纲模式：仅生成要点。需要长文时请打开「详细长文」后再生成。"}
            </div>
            <div className="rounded-lg bg-[#f7f9fc] border border-[#eef2f8] p-2.5 text-xs text-slate-600 leading-relaxed">
              可在中间预览区直接改标题/要点（Enter 新增要点，空要点 Backspace 删除）；演讲备注按页写入导出文件。点击「自动配图」会按 PPT 主题与本页内容联网检索配图，失败则用本地插画（封面/目录/结尾跳过）。
            </div>
            <Button
              block
              type="primary"
              ghost
              size="small"
              loading={outlineLoadingFrom === "sidebar"}
              onClick={() => {
                if (!detailedContent) setDetailedContent(true);
                void onGenerateOutline("sidebar", { forceDetailed: true });
              }}
            >
              一键生成详细长文
            </Button>
            <div>
              <div className="text-xs font-medium text-slate-700 mb-1">本页详细正文</div>
              <Input.TextArea
                value={active?.content || ""}
                placeholder="生成后出现详细论述；也可在此手动编写本页长文…"
                autoSize={{ minRows: 4, maxRows: 8 }}
                onBlur={endEditSession}
                onChange={(e) => updateActiveSlide({ content: e.target.value })}
              />
            </div>
          </div>
          ) : (
          <div className="p-3 space-y-3">
            <div className="rounded-lg bg-[#f7f9fc] border border-[#eef2f8] p-2.5">
              <div className="text-xs font-semibold text-slate-700 mb-1">本页配图推荐</div>
              <div className="flex items-start gap-2">
                <span className="text-2xl leading-none">{materialImage.icon}</span>
                <div className="min-w-0 flex-1">
                  <div className="text-xs font-medium text-slate-800">{materialImage.category}</div>
                  <div className="text-[10px] text-slate-500 mt-0.5 truncate" title={materialImage.searchHint}>
                    检索：{materialImage.searchHint}
                  </div>
                </div>
              </div>
              {active?.image?.url ? (
                <div className="mt-2 rounded-md overflow-hidden border border-[#e8eef7] h-20 relative">
                  <AuthImage
                    key={active.image.filename || active.image.url}
                    src={active.image.url}
                    className="w-full h-full object-cover"
                    alt=""
                    onLoadFailed={handleStaleSlideImage}
                  />
                </div>
              ) : null}
              <Button
                block
                size="small"
                type="primary"
                ghost
                className="mt-2"
                loading={materialImageLoading}
                disabled={!canApplySlideImage}
                onClick={() => void applyMaterialImage()}
              >
                {active?.image?.url ? "换一张配图" : "应用推荐配图"}
              </Button>
              {!canApplySlideImage ? (
                <div className="text-[10px] text-slate-400 mt-1">封面 / 目录 / 结尾页不支持配图</div>
              ) : null}
            </div>

            <div>
              <div className="text-xs font-semibold text-slate-700 mb-1.5">版式推荐</div>
              <div className="grid grid-cols-2 gap-1.5">
                {materialLayouts.slice(0, 4).map((l) => (
                  <button
                    key={l.layout}
                    type="button"
                    title={l.reason}
                    onClick={() => applyMaterialLayout(l.layout)}
                    className={`rounded-lg border px-2 py-2 text-left transition-colors ${
                      active?.layout === l.layout
                        ? "border-[#246BFE] bg-[#f0f6ff]"
                        : "border-[#e8eef7] hover:border-[#246BFE]/40 hover:bg-[#f7f9fc]"
                    }`}
                  >
                    <div className="text-xs font-medium text-slate-800">{l.label}</div>
                    <div className="text-[10px] text-slate-400 mt-0.5 line-clamp-2">{l.reason}</div>
                  </button>
                ))}
              </div>
            </div>

            <div>
              <div className="text-xs font-semibold text-slate-700 mb-1.5">图表素材</div>
              <div className="grid grid-cols-2 gap-1.5">
                {materialCharts.slice(0, 4).map((c) => {
                  const Icon =
                    c.kind === "bar"
                      ? BarChartOutlined
                      : c.kind === "line"
                        ? LineChartOutlined
                        : c.kind === "pie"
                          ? PieChartOutlined
                          : RadarChartOutlined;
                  return (
                    <button
                      key={c.kind}
                      type="button"
                      title={c.reason}
                      onClick={() => applyMaterialChart(c.kind)}
                      className="rounded-lg border border-[#e8eef7] px-2 py-2 text-left hover:border-[#246BFE]/40 hover:bg-[#f7f9fc] flex items-center gap-2"
                    >
                      <Icon className="text-base text-[#246BFE] shrink-0" />
                      <div className="min-w-0">
                        <div className="text-xs font-medium text-slate-800">{c.label}</div>
                        <div className="text-[10px] text-slate-400 truncate">{c.reason}</div>
                      </div>
                    </button>
                  );
                })}
              </div>
            </div>

            <div>
              <div className="text-xs font-semibold text-slate-700 mb-1.5">点缀图标</div>
              <div className="flex flex-wrap gap-1.5">
                {materialIcons.map((item, i) => (
                  <span
                    key={`${item.icon}-${i}`}
                    className="inline-flex items-center gap-1 rounded-full border border-[#e8eef7] bg-white px-2 py-1 text-[10px] text-slate-600"
                    title={item.label}
                  >
                    <span>{item.icon}</span>
                    <span className="max-w-[72px] truncate">{item.label}</span>
                  </span>
                ))}
              </div>
              <div className="text-[10px] text-slate-400 mt-1">图标建议可辅助卡片页 / 结尾页视觉点缀</div>
            </div>
          </div>
          )}

          <div className="px-3 pb-3">
            <div className="text-sm font-semibold mb-2">模板主题</div>
            <div className="grid grid-cols-2 gap-2">
              {THEMES.map((t) => (
                <button
                  key={t.name}
                  type="button"
                  onClick={() => setStyle(normalizePptStyle(t.name))}
                  className={`rounded-lg border p-2 text-left ${
                    normalizePptStyle(style) === t.name ? "border-[#246BFE]" : "border-[#e8eef7]"
                  }`}
                >
                  <div
                    className="h-10 rounded-md mb-1 relative overflow-hidden border border-black/10"
                    style={{
                      background:
                        t.variant === "aurora"
                          ? "linear-gradient(145deg, #000408 0%, #002028 55%, #000408 100%)"
                          : `linear-gradient(145deg, ${t.bg} 0%, ${t.bgAlt} 100%)`
                    }}
                  >
                    <span
                      className="absolute right-0 top-0 h-full w-2/5"
                      style={{
                        background:
                          t.variant === "aurora"
                            ? `linear-gradient(90deg, transparent, ${t.color})`
                            : t.color,
                        opacity: t.variant === "aurora" ? 0.75 : 0.85
                      }}
                    />
                  </div>
                  <div className="text-xs font-medium">{t.name}</div>
                  {t.hint ? <div className="text-[10px] text-slate-400 leading-tight mt-0.5">{t.hint}</div> : null}
                </button>
              ))}
            </div>
          </div>

          <div className="mt-auto border-t border-[#eef2f8] p-3 space-y-3">
            <div>
              <div className="flex items-center justify-between mb-1">
                <div className="text-sm font-semibold">大纲结构</div>
                <Button size="small" type="link" icon={<EditOutlined />} onClick={openOutlineEditor}>
                  编辑大纲
                </Button>
              </div>
              <pre className="text-[11px] leading-relaxed bg-[#f7f9fc] rounded-lg p-2 max-h-36 overflow-hidden whitespace-pre-wrap text-slate-600">
                {outlineText || "暂无大纲，请先生成详细大纲"}
              </pre>
            </div>
            <div>
              <div className="flex items-center justify-between mb-1 gap-1">
                <div className="text-sm font-semibold">演讲备注</div>
                <div className="flex items-center gap-1 shrink-0">
                  <Tag
                    className="cursor-pointer select-none m-0"
                    color="blue"
                    icon={notesLoading ? <LoadingOutlined /> : undefined}
                    onClick={() => {
                      if (notesLoading) return;
                      void generateActiveNotes();
                    }}
                  >
                    {notesLoading ? "生成中…" : "AI 生成"}
                  </Tag>
                  <Tag
                    className="cursor-pointer select-none m-0"
                    onClick={() => {
                      if (notesLoading) return;
                      void generateAllNotes();
                    }}
                  >
                    全部生成
                  </Tag>
                </div>
              </div>
              <p className="text-[10px] text-slate-400 mb-1 leading-snug">
                备注按页生成，不会随「生成大纲」自动写入；生成后可在下方编辑，导出时写入 PPT 备注窗格。
              </p>
              <Input.TextArea
                value={active?.notes || ""}
                placeholder="本页演讲备注，导出 PPT 时写入备注窗格…"
                onBlur={endEditSession}
                onChange={(e) => updateActiveSlide({ notes: e.target.value })}
                autoSize={{ minRows: 3, maxRows: 5 }}
                maxLength={500}
                showCount
                disabled={notesLoading}
              />
            </div>
          </div>
          </div>
        </aside>
      </div>

      <Modal
        title="编辑大纲"
        open={outlineEditorOpen}
        onCancel={() => setOutlineEditorOpen(false)}
        onOk={applyOutlineEditor}
        okText="应用大纲"
        cancelText="取消"
        width={720}
        destroyOnClose
      >
        <p className="text-xs text-slate-500 mb-2">
          每页一行标题（如 <code>1. 封面</code>），要点用 <code>- </code> 开头；可选{" "}
          <code>【正文】</code> 写详细说明。保存后按顺序回写幻灯片，配图与版式尽量保留。
        </p>
        <Input.TextArea
          value={outlineDraft}
          onChange={(e) => setOutlineDraft(e.target.value)}
          autoSize={{ minRows: 14, maxRows: 28 }}
          placeholder={"1. 封面\n  - 副标题\n2. 目录\n  - 第一章\n  【正文】本页说明…"}
        />
      </Modal>

      <PptSlideshow
        open={playing}
        slideCount={slides.length}
        activeIndex={activeIndex}
        onActiveIndexChange={setActiveIndex}
        onClose={() => setPlaying(false)}
        renderSlide={() => renderSlideStage(false, "", true)}
      />
    </div>
  );
}
