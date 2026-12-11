import { useCallback, useEffect, useRef, useState } from "react";
import { Link } from "react-router-dom";
import { message } from "antd";
import {
  fetchObserveRuns,
  fetchObserveSnapshot,
  type ObserveSnapshot
} from "../../services/workflow";
import { useAuthStore } from "../../stores/auth";
import "./mobile-observe.css";

type RunItem = {
  run_id: string;
  task_id: string;
  workflow_id: string;
  name: string;
  status: string;
  log_count: number;
  created_at?: string | null;
};

type Trace = { at: string; path: string; ok: boolean; detail: string };

const STATUS_TEXT: Record<string, string> = {
  running: "运行中",
  waiting_human: "人审暂停",
  success: "成功",
  failed: "失败",
  idle: "未执行",
  queued: "排队"
};

function stamp() {
  return new Date().toLocaleTimeString("zh-CN", { hour12: false });
}

export default function MobileObservePage() {
  const email = useAuthStore((s) => s.user?.email || "observer");
  const [filter, setFilter] = useState<string>("");
  const [runs, setRuns] = useState<RunItem[]>([]);
  const [snap, setSnap] = useState<ObserveSnapshot | null>(null);
  const [view, setView] = useState<"list" | "detail">("list");
  const [loading, setLoading] = useState(false);
  const [probing, setProbing] = useState(true);
  const [traces, setTraces] = useState<Trace[]>([]);
  const [pollCount, setPollCount] = useState(0);
  const taskRef = useRef<string | null>(null);
  const timerRef = useRef<number | null>(null);

  const pushTrace = useCallback((path: string, ok: boolean, detail: string) => {
    setTraces((prev) => [{ at: stamp(), path, ok, detail }, ...prev].slice(0, 14));
  }, []);

  const loadRuns = useCallback(async () => {
    setLoading(true);
    try {
      const res = await fetchObserveRuns(20, filter || undefined);
      const items = (res.data?.items || []) as RunItem[];
      setRuns(items);
      pushTrace(
        "GET /workflow/observe/runs",
        true,
        `${items.length} runs${filter ? ` · status=${filter}` : ""}`
      );
    } catch (err: unknown) {
      const detail =
        (err as { response?: { data?: { detail?: string } } })?.response?.data?.detail ||
        (err instanceof Error ? err.message : "加载失败");
      pushTrace("GET /workflow/observe/runs", false, String(detail));
      message.error(String(detail));
    } finally {
      setLoading(false);
    }
  }, [filter, pushTrace]);

  const loadSnap = useCallback(
    async (taskId: string, silent = false) => {
      try {
        const res = await fetchObserveSnapshot(taskId);
        const data = res.data;
        setSnap(data);
        setPollCount((n) => n + 1);
        if (!silent) {
          pushTrace(
            `GET /workflow/observe/${taskId}`,
            true,
            `status=${data.status} · superstep=${data.current_superstep ?? "-"} · logs=${data.log_count}`
          );
        } else {
          pushTrace(
            `POLL observe/${taskId.slice(0, 10)}…`,
            true,
            `log_count=${data.log_count} · ${data.status}`
          );
        }
        return data;
      } catch (err: unknown) {
        const detail =
          (err as { response?: { data?: { detail?: string } } })?.response?.data?.detail ||
          (err instanceof Error ? err.message : "观测失败");
        pushTrace(`GET /workflow/observe/${taskId}`, false, String(detail));
        if (!silent) message.error(String(detail));
        return null;
      }
    },
    [pushTrace]
  );

  useEffect(() => {
    void loadRuns();
  }, [loadRuns]);

  // 探针轮询：运行中 / 人审暂停时持续拉快照
  useEffect(() => {
    if (timerRef.current) {
      window.clearInterval(timerRef.current);
      timerRef.current = null;
    }
    if (!probing || view !== "detail" || !taskRef.current) return;
    const taskId = taskRef.current;
    const tick = () => {
      void loadSnap(taskId, true).then((data) => {
        if (!data) return;
        if (data.status === "success" || data.status === "failed") {
          // 终态后减慢：停轮询
          if (timerRef.current) {
            window.clearInterval(timerRef.current);
            timerRef.current = null;
          }
        }
      });
    };
    timerRef.current = window.setInterval(tick, 1500);
    return () => {
      if (timerRef.current) {
        window.clearInterval(timerRef.current);
        timerRef.current = null;
      }
    };
  }, [probing, view, loadSnap, snap?.status]);

  const openRun = async (item: RunItem) => {
    taskRef.current = item.task_id;
    setView("detail");
    setSnap(null);
    await loadSnap(item.task_id, false);
  };

  return (
    <div className="mobs-stage">
      <aside className="mobs-rail">
        <div className="mobs-eyebrow">方案 A · Orchestration Probe</div>
        <h1>移动编排观测台</h1>
        <p className="mobs-lead">
          不做表单搬运。手机作为 <b>WorkflowRun 探针</b>：读 Superstep / 节点态 /
          模块调用痕迹，1.5s 轮询同一套 DB 快照，与 PC 画布同源。
        </p>
        <ul className="mobs-bullets">
          <li>GET /workflow/observe/runs</li>
          <li>GET /workflow/observe/&#123;task_id&#125;</li>
          <li>pipeline ← nodes + logs 推导</li>
          <li>api_calls ← 日志探针解析</li>
        </ul>
        <div className="mobs-links">
          <Link to="/m/dispatch">任务编排器 →</Link>
          <Link to="/workflow">PC 工作流画布 →</Link>
          <Link to="/m/review">人审决策端 →</Link>
        </div>
      </aside>

      <div className="mobs-phone">
        <div className="mobs-phone-inner">
          <div className="mobs-notch" />
          <header className="mobs-top">
            <div>
              <div className="mobs-title">{view === "list" ? "Run 探针" : "Superstep"}</div>
              <div className="mobs-sub">{email}</div>
            </div>
            <button
              type="button"
              className={`mobs-probe-btn ${probing ? "on" : ""}`}
              onClick={() => setProbing((v) => !v)}
            >
              {probing ? "探针 ON" : "探针 OFF"}
            </button>
          </header>

          {view === "list" ? (
            <div className="mobs-body">
              <div className="mobs-filters">
                {[
                  ["", "全部"],
                  ["running", "运行"],
                  ["waiting_human", "人审"],
                  ["failed", "失败"],
                  ["success", "成功"]
                ].map(([k, label]) => (
                  <button
                    key={k || "all"}
                    type="button"
                    className={filter === k ? "active" : ""}
                    onClick={() => setFilter(k)}
                  >
                    {label}
                  </button>
                ))}
              </div>
              <button type="button" className="mobs-refresh" disabled={loading} onClick={() => void loadRuns()}>
                {loading ? "加载中…" : "刷新列表"}
              </button>
              {runs.length === 0 ? (
                <div className="mobs-empty">
                  暂无 Run。请先在 PC 跑一次工作流，再回到本页刷新。
                </div>
              ) : (
                runs.map((r) => (
                  <button key={r.task_id} type="button" className="mobs-card" onClick={() => void openRun(r)}>
                    <div className="mobs-card-row">
                      <span className={`mobs-pill ${r.status}`}>{STATUS_TEXT[r.status] || r.status}</span>
                      <span className="mobs-meta">logs {r.log_count}</span>
                    </div>
                    <div className="mobs-card-title">{r.name || "未命名流程"}</div>
                    <div className="mobs-meta">task={r.task_id}</div>
                  </button>
                ))
              )}
            </div>
          ) : (
            <div className="mobs-body">
              <button type="button" className="mobs-back" onClick={() => setView("list")}>
                ← 返回列表
              </button>
              {!snap ? (
                <div className="mobs-empty">拉取快照中…</div>
              ) : (
                <>
                  <div className="mobs-hero">
                    <div className="mobs-hero-kicker">WorkflowRun Observer</div>
                    <div className="mobs-hero-title">{snap.name}</div>
                    <div className="mobs-hero-stats">
                      <div>
                        <strong>{STATUS_TEXT[snap.status] || snap.status}</strong>
                        <span>run.status</span>
                      </div>
                      <div>
                        <strong>#{snap.current_superstep ?? "-"}</strong>
                        <span>superstep</span>
                      </div>
                      <div>
                        <strong>{pollCount}</strong>
                        <span>probe ticks</span>
                      </div>
                    </div>
                  </div>

                  <div className="mobs-section">节点流水线</div>
                  <div className="mobs-pipe">
                    {snap.pipeline.map((n) => (
                      <div
                        key={n.node_id}
                        className={`mobs-step ${n.status} ${n.is_current ? "current" : ""}`}
                      >
                        <div className="mobs-step-idx">S{n.superstep}</div>
                        <div className="mobs-step-body">
                          <div className="mobs-step-label">{n.label}</div>
                          <div className="mobs-step-meta">
                            {n.node_type} · {STATUS_TEXT[n.status] || n.status}
                            {n.is_current ? " · CURRENT" : ""}
                          </div>
                        </div>
                      </div>
                    ))}
                  </div>

                  <div className="mobs-section">模块调用探针</div>
                  <div className="mobs-calls">
                    {(snap.api_calls || []).length === 0 ? (
                      <div className="mobs-empty tight">日志中未解析到模块 API 痕迹</div>
                    ) : (
                      snap.api_calls.map((c, i) => (
                        <div key={`${c.time}-${i}`} className="mobs-call">
                          <span className="mod">{c.module}</span>
                          <span className="msg">{c.message}</span>
                        </div>
                      ))
                    )}
                  </div>

                  <div className="mobs-section">执行日志（尾部）</div>
                  <div className="mobs-logs">
                    {(snap.logs || []).slice(-12).map((log, i) => (
                      <div key={i} className={`mobs-log ${String(log.level || "info")}`}>
                        <span>{String(log.time || "").slice(11, 19)}</span>
                        <span>{String(log.message || "")}</span>
                      </div>
                    ))}
                  </div>

                  <div className="mobs-tech">
                    <div>task_id = {snap.task_id}</div>
                    <div>workflow_id = {snap.workflow_id}</div>
                    <div>paused = {snap.paused_node_id || "-"}</div>
                    <div>source = {snap.probe?.source || "WorkflowRun"}</div>
                  </div>

                  <div className="mobs-actions">
                    {snap.status === "waiting_human" && (
                      <Link className="mobs-btn primary" to="/m/review">
                        转到人审决策端
                      </Link>
                    )}
                    <Link className="mobs-btn ghost" to="/workflow">
                      PC 画布核对
                    </Link>
                    <button type="button" className="mobs-btn ghost" onClick={() => void loadSnap(snap.task_id, false)}>
                      立即探针
                    </button>
                  </div>
                </>
              )}
            </div>
          )}
        </div>
      </div>

      <aside className="mobs-rail mobs-rail-right">
        <div className="mobs-trace-title">Probe Trace</div>
        <div className="mobs-trace-list">
          {traces.length === 0 ? (
            <div className="mobs-empty">操作后显示观测请求</div>
          ) : (
            traces.map((t, i) => (
              <div key={`${t.at}-${i}`} className={`mobs-trace ${t.ok ? "ok" : "bad"}`}>
                <div className="mobs-trace-head">
                  <span>{t.at}</span>
                  <span>{t.ok ? "OK" : "ERR"}</span>
                </div>
                <div className="mobs-trace-path">{t.path}</div>
                <div className="mobs-trace-detail">{t.detail}</div>
              </div>
            ))
          )}
        </div>
      </aside>
    </div>
  );
}
