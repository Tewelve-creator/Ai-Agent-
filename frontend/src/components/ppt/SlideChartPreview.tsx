import type { ChartKind } from "../../utils/pptMaterials";

const PIE_PALETTE = ["#246BFE", "#00E5CC", "#34D399", "#FB923C", "#A78BFA", "#F472B6"];

export type SlideChartPreviewData = {
  kind?: ChartKind;
  title?: string;
  categories: string[];
  series: { name: string; values: number[]; color?: string }[];
};

type Props = {
  chart: SlideChartPreviewData;
  accent?: string;
};

function polarPoint(cx: number, cy: number, r: number, angleRad: number) {
  return { x: cx + r * Math.cos(angleRad), y: cy + r * Math.sin(angleRad) };
}

function kindLabel(kind: ChartKind): string {
  if (kind === "line") return "折线图";
  if (kind === "pie") return "饼图";
  if (kind === "radar") return "雷达图";
  return "柱状图";
}

function ChartKindBadge({ kind }: { kind: ChartKind }) {
  return (
    <div
      className="absolute top-1 right-1 z-10 px-1.5 py-0.5 rounded text-[10px] font-medium"
      style={{ background: "rgba(15,23,42,0.72)", color: "#E2E8F0" }}
    >
      {kindLabel(kind)}
    </div>
  );
}

function BarChart({ chart, accent }: Props) {
  const { categories, series } = chart;
  const max = Math.max(1, ...series.flatMap((s) => s.values));
  return (
    <div className="flex-1 min-h-0 flex flex-col">
      <div className="flex-1 flex items-end justify-around gap-2 px-2" style={{ minHeight: 120 }}>
        {categories.map((cat, ci) => (
          <div key={`${cat}-${ci}`} className="flex-1 flex flex-col items-center justify-end h-full gap-1">
            <div className="flex items-end gap-1 w-full justify-center" style={{ height: "85%" }}>
              {series.map((s) => (
                <div
                  key={`${cat}-${s.name}`}
                  className="w-3 rounded-t-sm"
                  style={{
                    height: `${((s.values[ci] ?? 0) / max) * 100}%`,
                    background: s.color || accent || "#246BFE",
                    minHeight: 4
                  }}
                  title={`${s.name}: ${s.values[ci] ?? 0}`}
                />
              ))}
            </div>
            <div className="text-[10px] truncate max-w-full" style={{ color: "#CBD5E1" }}>
              {cat}
            </div>
          </div>
        ))}
      </div>
      <Legend series={series} accent={accent} />
    </div>
  );
}

function LineChart({ chart, accent }: Props) {
  const { categories, series } = chart;
  const max = Math.max(1, ...series.flatMap((s) => s.values));
  const w = 280;
  const h = 120;
  const padX = 16;
  const padY = 14;
  const innerW = w - padX * 2;
  const innerH = h - padY * 2;
  const n = Math.max(1, categories.length - 1);

  return (
    <div className="flex-1 min-h-0 flex flex-col">
      <svg viewBox={`0 0 ${w} ${h}`} className="w-full flex-1" preserveAspectRatio="none" aria-hidden>
        {[0.25, 0.5, 0.75, 1].map((t) => {
          const y = padY + innerH * (1 - t);
          return (
            <line
              key={t}
              x1={padX}
              y1={y}
              x2={w - padX}
              y2={y}
              stroke="rgba(148,163,184,0.25)"
              strokeWidth={1}
            />
          );
        })}
        {series.map((s) => {
          const color = s.color || accent || "#246BFE";
          const pts = categories.map((_, i) => {
            const x = padX + (categories.length <= 1 ? innerW / 2 : (i / n) * innerW);
            const y = padY + innerH * (1 - (s.values[i] ?? 0) / max);
            return { x, y, v: s.values[i] ?? 0 };
          });
          const d = pts.map((p, i) => `${i === 0 ? "M" : "L"}${p.x},${p.y}`).join(" ");
          const area =
            pts.length > 1
              ? `${d} L${pts[pts.length - 1].x},${padY + innerH} L${pts[0].x},${padY + innerH} Z`
              : "";
          return (
            <g key={s.name}>
              {area ? <path d={area} fill={color} opacity={0.12} /> : null}
              <path
                d={d}
                fill="none"
                stroke={color}
                strokeWidth={2.5}
                strokeLinejoin="round"
                strokeLinecap="round"
              />
              {pts.map((p, i) => (
                <circle key={`${s.name}-${i}`} cx={p.x} cy={p.y} r={3.5} fill={color} stroke="#0f172a" strokeWidth={1}>
                  <title>{`${s.name}: ${p.v}`}</title>
                </circle>
              ))}
            </g>
          );
        })}
      </svg>
      <div className="flex justify-around px-1 mt-0.5">
        {categories.map((cat) => (
          <div key={cat} className="text-[10px] truncate max-w-[4.5rem] text-center" style={{ color: "#CBD5E1" }}>
            {cat}
          </div>
        ))}
      </div>
      <Legend series={series} accent={accent} />
    </div>
  );
}

function PieChart({ chart }: Props) {
  const { categories, series } = chart;
  const values = series[0]?.values || [];
  const total = Math.max(1, values.reduce((a, b) => a + b, 0));
  const cx = 70;
  const cy = 70;
  const r = 52;
  let angle = -Math.PI / 2;
  const slices = categories.map((cat, i) => {
    const v = values[i] ?? 0;
    const sweep = (v / total) * Math.PI * 2;
    const start = angle;
    const end = angle + sweep;
    angle = end;
    const large = sweep > Math.PI ? 1 : 0;
    const p0 = polarPoint(cx, cy, r, start);
    const p1 = polarPoint(cx, cy, r, end);
    const d = `M ${cx} ${cy} L ${p0.x} ${p0.y} A ${r} ${r} 0 ${large} 1 ${p1.x} ${p1.y} Z`;
    return {
      cat,
      v,
      d,
      color: PIE_PALETTE[i % PIE_PALETTE.length],
      pct: Math.round((v / total) * 100)
    };
  });

  return (
    <div className="flex-1 min-h-0 flex items-center gap-2">
      <svg viewBox="0 0 140 140" className="w-[46%] shrink-0" aria-hidden>
        {slices.map((s) => (
          <path key={s.cat} d={s.d} fill={s.color} stroke="#0f172a" strokeWidth={1}>
            <title>{`${s.cat}: ${s.v} (${s.pct}%)`}</title>
          </path>
        ))}
        <circle cx={cx} cy={cy} r={22} fill="rgba(15,23,42,0.85)" />
      </svg>
      <div className="flex-1 flex flex-col gap-1 min-w-0 overflow-auto max-h-[140px]">
        {slices.map((s) => (
          <div key={s.cat} className="flex items-center gap-1.5 text-[10px]" style={{ color: "#E8F0FA" }}>
            <span className="w-2 h-2 rounded-sm shrink-0" style={{ background: s.color }} />
            <span className="truncate flex-1">{s.cat}</span>
            <span className="opacity-70 shrink-0">{s.pct}%</span>
          </div>
        ))}
      </div>
    </div>
  );
}

function RadarChart({ chart, accent }: Props) {
  const { categories, series } = chart;
  const cats = (categories.length >= 3 ? categories : [...categories, "维度A", "维度B", "维度C"]).slice(0, 6);
  const max = Math.max(
    1,
    ...series.flatMap((s) => cats.map((_, i) => s.values[i] ?? 40 + i * 10))
  );
  const cx = 90;
  const cy = 90;
  const r = 58;
  const count = cats.length;

  const ringPoints = (ratio: number) =>
    cats
      .map((_, i) => {
        const a = -Math.PI / 2 + (i / count) * Math.PI * 2;
        const p = polarPoint(cx, cy, r * ratio, a);
        return `${p.x},${p.y}`;
      })
      .join(" ");

  return (
    <div className="flex-1 min-h-0 flex flex-col">
      <svg viewBox="0 0 180 180" className="w-full flex-1 min-h-[130px]" aria-hidden>
        {[0.25, 0.5, 0.75, 1].map((t) => (
          <polygon
            key={t}
            points={ringPoints(t)}
            fill={t === 1 ? "rgba(36,107,254,0.06)" : "none"}
            stroke="rgba(148,163,184,0.35)"
            strokeWidth={1}
          />
        ))}
        {cats.map((cat, i) => {
          const a = -Math.PI / 2 + (i / count) * Math.PI * 2;
          const p = polarPoint(cx, cy, r, a);
          const label = polarPoint(cx, cy, r + 16, a);
          return (
            <g key={`${cat}-${i}`}>
              <line x1={cx} y1={cy} x2={p.x} y2={p.y} stroke="rgba(148,163,184,0.35)" strokeWidth={1} />
              <text
                x={label.x}
                y={label.y}
                textAnchor="middle"
                dominantBaseline="middle"
                fill="#E2E8F0"
                fontSize={9}
                fontWeight={500}
              >
                {cat.slice(0, 5)}
              </text>
            </g>
          );
        })}
        {series.map((s, si) => {
          const color = s.color || accent || (si === 0 ? "#246BFE" : "#00E5CC");
          const pts = cats
            .map((_, i) => {
              const a = -Math.PI / 2 + (i / count) * Math.PI * 2;
              const val = s.values[i] ?? 40 + i * 10;
              const p = polarPoint(cx, cy, r * (val / max), a);
              return { ...p, val };
            });
          const poly = pts.map((p) => `${p.x},${p.y}`).join(" ");
          return (
            <g key={s.name}>
              <polygon points={poly} fill={color} fillOpacity={0.28} stroke={color} strokeWidth={2.5} />
              {pts.map((p, i) => (
                <circle key={`${s.name}-pt-${i}`} cx={p.x} cy={p.y} r={3} fill={color} stroke="#0f172a" strokeWidth={1}>
                  <title>{`${s.name}: ${p.val}`}</title>
                </circle>
              ))}
            </g>
          );
        })}
      </svg>
      <Legend series={series} accent={accent} />
    </div>
  );
}

function Legend({
  series,
  accent
}: {
  series: { name: string; color?: string }[];
  accent?: string;
}) {
  if (series.length <= 1) return null;
  return (
    <div className="flex justify-center gap-3 mt-1 flex-wrap">
      {series.map((s) => (
        <div key={s.name} className="flex items-center gap-1 text-[10px]" style={{ color: "#E8F0FA" }}>
          <span className="w-2 h-2 rounded-sm" style={{ background: s.color || accent || "#246BFE" }} />
          {s.name}
        </div>
      ))}
    </div>
  );
}

/** PPT 幻灯片内嵌图表预览：按 kind 真实区分柱状 / 折线 / 饼图 / 雷达 */
export function SlideChartPreview({ chart, accent }: Props) {
  const kind: ChartKind = chart.kind || "bar";
  return (
    <div className="relative flex-1 min-h-0 flex flex-col">
      <ChartKindBadge kind={kind} />
      {kind === "line" ? (
        <LineChart chart={chart} accent={accent} />
      ) : kind === "pie" ? (
        <PieChart chart={chart} accent={accent} />
      ) : kind === "radar" ? (
        <RadarChart chart={chart} accent={accent} />
      ) : (
        <BarChart chart={chart} accent={accent} />
      )}
    </div>
  );
}
