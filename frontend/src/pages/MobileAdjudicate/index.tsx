import { useCallback, useEffect, useMemo, useState } from "react";
import { Link } from "react-router-dom";
import { message } from "antd";
import {
  applyAdjudication,
  fetchAdjudicateRuns,
  fetchAdjudicateSnapshot,
  resynthAdjudication,
  type AdjudicateSnapshot
} from "../../services/adjudicate";
import { useAuthStore } from "../../stores/auth";
import "./mobile-adjudicate.css";

type RunItem = {
  task_id: string;
  task: string;
  has_inquiry: boolean;
  risk_count: number;
  draft_email_id?: number | null;
  created_at?: string | null;
};

type Trace = { at: string; path: string; ok: boolean; detail: string };

function stamp() {
  return new Date().toLocaleTimeString("zh-CN", { hour12: false });
}

export default function MobileAdjudicatePage() {
  const email = useAuthStore((s) => s.user?.email || "");
  const [runs, setRuns] = useState<RunItem[]>([]);
  const [snap, setSnap] = useState<AdjudicateSnapshot | null>(null);
  const [view, setView] = useState<"list" | "detail">("list");
  const [draft, setDraft] = useState("");
  const [rejected, setRejected] = useState<string[]>([]);
  const [adopted, setAdopted] = useState<number[]>([]);
  const [loading, setLoading] = useState(false);
  const [acting, setActing] = useState(false);
  const [traces, setTraces] = useState<Trace[]>([]);

  const pushTrace = useCallback((path: string, ok: boolean, detail: string) => {
    setTraces((prev) => [{ at: stamp(), path, ok, detail }, ...prev].slice(0, 16));
  }, []);

  const loadRuns = useCallback(async () => {
    setLoading(true);
    try {
      const res = await fetchAdjudicateRuns(20);
      setRuns((res.data?.items || []) as RunItem[]);
      pushTrace("GET /agents/adjudicate/runs", true, `${res.data?.total ?? 0} runs`);
    } catch (err: unknown) {
      const detail =
        (err as { response?: { data?: { detail?: string } } })?.response?.data?.detail ||
        (err instanceof Error ? err.message : "加载失败");
      pushTrace("GET /agents/adjudicate/runs", false, String(detail));
      message.error(String(detail));
    } finally {
      setLoading(false);
    }
  }, [pushTrace]);

  useEffect(() => {
    void loadRuns();
  }, [loadRuns]);

  const openRun = async (taskId: string) => {
    setActing(true);
    try {
      const res = await fetchAdjudicateSnapshot(taskId);
      const data = res.data;
      setSnap(data);
      setDraft(data.external_draft || "");
      setRejected(data.rejected_sources || []);
      setAdopted(data.adjudication?.adopted_risk_indexes || []);
      setView("detail");
      pushTrace(
        `GET /agents/adjudicate/${taskId}`,
        true,
        `risks=${data.internal_risks.length} · inquiry=${data.has_inquiry}`
      );
    } catch (err: unknown) {
      const detail =
        (err as { response?: { data?: { detail?: string } } })?.response?.data?.detail ||
        (err instanceof Error ? err.message : "打开失败");
      pushTrace(`GET /agents/adjudicate/${taskId}`, false, String(detail));
      message.error(String(detail));
    } finally {
      setActing(false);
    }
  };

  const toggleReject = (id: string) => {
    setRejected((prev) => (prev.includes(id) ? prev.filter((x) => x !== id) : [...prev, id]));
  };

  const toggleAdopt = (idx: number) => {
    setAdopted((prev) => (prev.includes(idx) ? prev.filter((x) => x !== idx) : [...prev, idx]));
  };

  const onApply = async () => {
    if (!snap) return;
    setActing(true);
    try {
      const res = await applyAdjudication(snap.task_id, {
        external_draft: draft,
        adopt_risk_indexes: adopted,
        reject_sources: rejected,
        sync_draft_mail: true
      });
      setSnap(res.data);
      setDraft(res.data.external_draft || "");
      setRejected(res.data.rejected_sources || []);
      setAdopted(res.data.adjudication?.adopted_risk_indexes || []);
      pushTrace(
        `POST /agents/adjudicate/${snap.task_id}/apply`,
        true,
        `adopt=${adopted.length} · reject=${rejected.join(",") || "-"}`
      );
      message.success("已裁决并落库（可同步草稿箱）");
    } catch (err: unknown) {
      const detail =
        (err as { response?: { data?: { detail?: string } } })?.response?.data?.detail ||
        (err instanceof Error ? err.message : "裁决失败");
      pushTrace(`POST .../apply`, false, String(detail));
      message.error(String(detail));
    } finally {
      setActing(false);
    }
  };

  const onResynth = async () => {
    if (!snap) return;
    setActing(true);
    try {
      // 先把当前驳回源落盘，再 resynth
      await applyAdjudication(snap.task_id, {
        external_draft: draft,
        adopt_risk_indexes: adopted,
        reject_sources: rejected,
        sync_draft_mail: false
      });
      const res = await resynthAdjudication(snap.task_id);
      setSnap(res.data);
      setDraft(res.data.external_draft || "");
      setRejected(res.data.rejected_sources || []);
      pushTrace(
        `POST /agents/adjudicate/${snap.task_id}/resynth`,
        true,
        `rejected=${(res.data.rejected_sources || []).join(",") || "-"} · risks=${res.data.internal_risks.length}`
      );
      message.success("已按驳回源重新 synthesis");
    } catch (err: unknown) {
      const detail =
        (err as { response?: { data?: { detail?: string } } })?.response?.data?.detail ||
        (err instanceof Error ? err.message : "再合成失败");
      pushTrace(`POST .../resynth`, false, String(detail));
      message.error(String(detail));
    } finally {
      setActing(false);
    }
  };

  const riskHint = useMemo(() => {
    if (!snap?.internal_risks?.length) return "无内部风险条（非询价综合任务也可能为空）";
    return `${snap.internal_risks.length} 条内部风险 · 勾选后「应用裁决」写入对外草稿约束`;
  }, [snap]);

  return (
    <div className="madj-stage">
      <aside className="madj-rail">
        <div className="madj-eyebrow">方案 C · Three-Source Adjudication</div>
        <h1>三源裁决台</h1>
        <p className="madj-lead">
          移动端做 <b>冲突裁决</b>：左对外草稿、右内部风险与三源状态；可分源驳回、吸纳风险改写，并触发
          <code> resynth </code>（不是简单拼接）。
        </p>
        <ul className="madj-bullets">
          <li>GET /agents/adjudicate/&#123;task_id&#125;</li>
          <li>POST .../apply 采纳风险 / 分源驳回</li>
          <li>POST .../resynth 再跑 synthesis</li>
        </ul>
        <div className="madj-links">
          <Link to="/multi-agent">PC 多 Agent →</Link>
          <Link to="/m/dispatch">任务编排器 →</Link>
          <Link to="/m/observe">观测台 →</Link>
        </div>
      </aside>

      <div className="madj-phone">
        <div className="madj-phone-inner">
          <div className="madj-notch" />
          <header className="madj-top">
            <div>
              <div className="madj-title">{view === "list" ? "裁决队列" : "三源裁决"}</div>
              <div className="madj-sub">{email || "adjudicator"}</div>
            </div>
            <button
              type="button"
              className="madj-chip"
              disabled={loading}
              onClick={() => (view === "list" ? void loadRuns() : setView("list"))}
            >
              {view === "list" ? (loading ? "…" : "刷新") : "列表"}
            </button>
          </header>

          {view === "list" ? (
            <div className="madj-body">
              <div className="madj-banner">从多 Agent Run 进入 · 优先询价综合</div>
              {runs.length === 0 ? (
                <div className="madj-empty">
                  暂无协同记录。请先到 PC「多 Agent」跑询价综合，再回来刷新。
                </div>
              ) : (
                runs.map((r) => (
                  <button
                    key={r.task_id}
                    type="button"
                    className="madj-card"
                    disabled={acting}
                    onClick={() => void openRun(r.task_id)}
                  >
                    <div className="madj-card-row">
                      <span className={`madj-pill ${r.has_inquiry ? "ok" : ""}`}>
                        {r.has_inquiry ? "询价综合" : "普通协同"}
                      </span>
                      <span className="madj-meta">风险 {r.risk_count}</span>
                    </div>
                    <div className="madj-card-title">{r.task || r.task_id}</div>
                    <div className="madj-meta">task={r.task_id}</div>
                  </button>
                ))
              )}
            </div>
          ) : snap ? (
            <div className="madj-body">
              <div className="madj-hero">
                <div className="madj-hero-kicker">Adjudication</div>
                <div className="madj-hero-title">{snap.task.slice(0, 42)}{snap.task.length > 42 ? "…" : ""}</div>
                <div className="madj-hero-meta">
                  {snap.has_inquiry ? "含 synthesis" : "无 inquiry 包"} · planner={snap.planner_source || "-"}
                </div>
              </div>

              <div className="madj-section">三源状态（点选=驳回该源）</div>
              <div className="madj-sources">
                {snap.sources.map((s) => {
                  const on = rejected.includes(s.id);
                  return (
                    <button
                      key={s.id}
                      type="button"
                      className={`madj-src ${on ? "rejected" : ""}`}
                      onClick={() => toggleReject(s.id)}
                    >
                      <div className="madj-src-top">
                        <b>{s.label}</b>
                        <span>{on ? "已驳回" : s.status}</span>
                      </div>
                      <div className="madj-src-sum">{s.summary}</div>
                      {s.view_path && (
                        <Link
                          className="madj-src-link"
                          to={s.view_path}
                          onClick={(e) => e.stopPropagation()}
                        >
                          核对依据 →
                        </Link>
                      )}
                    </button>
                  );
                })}
              </div>

              <div className="madj-section">对外草稿（可编辑）</div>
              <textarea className="madj-draft" value={draft} onChange={(e) => setDraft(e.target.value)} />

              <div className="madj-section">内部风险 · {riskHint}</div>
              <div className="madj-risks">
                {(snap.internal_risks || []).length === 0 ? (
                  <div className="madj-empty tight">无风险条</div>
                ) : (
                  snap.internal_risks.map((r, i) => (
                    <label key={i} className={`madj-risk ${adopted.includes(i) ? "on" : ""}`}>
                      <input type="checkbox" checked={adopted.includes(i)} onChange={() => toggleAdopt(i)} />
                      <span>
                        {i + 1}. {r}
                      </span>
                    </label>
                  ))
                )}
              </div>

              <div className="madj-actions">
                <button type="button" className="madj-btn primary" disabled={acting} onClick={() => void onApply()}>
                  应用裁决（改稿+落库）
                </button>
                <button type="button" className="madj-btn accent" disabled={acting} onClick={() => void onResynth()}>
                  按驳回源再合成 resynth
                </button>
                {snap.draft_email_id != null && (
                  <Link className="madj-btn ghost" to={`/email?folder=drafts&id=${snap.draft_email_id}`}>
                    打开草稿箱 #{String(snap.draft_email_id)}
                  </Link>
                )}
              </div>
            </div>
          ) : (
            <div className="madj-empty">加载中…</div>
          )}
        </div>
      </div>

      <aside className="madj-rail madj-rail-right">
        <div className="madj-trace-title">Adjudicate Trace</div>
        <div className="madj-trace-list">
          {traces.length === 0 ? (
            <div className="madj-empty">操作后显示 API</div>
          ) : (
            traces.map((t, i) => (
              <div key={`${t.at}-${i}`} className={`madj-trace ${t.ok ? "ok" : "bad"}`}>
                <div className="madj-trace-head">
                  <span>{t.at}</span>
                  <span>{t.ok ? "OK" : "ERR"}</span>
                </div>
                <div className="madj-trace-path">{t.path}</div>
                <div className="madj-trace-detail">{t.detail}</div>
              </div>
            ))
          )}
        </div>
      </aside>
    </div>
  );
}
