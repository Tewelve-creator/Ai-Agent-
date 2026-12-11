import { useCallback, useEffect, useMemo, useState } from "react";
import { Link } from "react-router-dom";
import { message } from "antd";
import {
  fetchPendingReview,
  fetchPendingReviewInbox,
  fetchWorkflowRunDetail,
  resumeWorkflowReview
} from "../../services/workflow";
import { useAuthStore } from "../../stores/auth";
import "./mobile-review.css";

type PendingItem = {
  run_id: string;
  task_id: string;
  workflow_id: string;
  name: string;
  status: string;
  paused_node_id?: string | null;
  draft?: string;
  email_id?: number | string | null;
  email_subject?: string | null;
  draft_email_id?: number | string | null;
  require_reason?: boolean;
  created_at?: string | null;
};

type ApiTrace = {
  at: string;
  method: string;
  path: string;
  ok: boolean;
  detail: string;
};

type View = "list" | "detail";

function nowStamp() {
  return new Date().toLocaleTimeString("zh-CN", { hour12: false });
}

export default function MobileReviewPage() {
  const accountEmail = useAuthStore((s) => s.user?.email || "当前用户");
  const [view, setView] = useState<View>("list");
  const [loading, setLoading] = useState(false);
  const [acting, setActing] = useState(false);
  const [items, setItems] = useState<PendingItem[]>([]);
  const [active, setActive] = useState<PendingItem | null>(null);
  const [draft, setDraft] = useState("");
  const [comment, setComment] = useState("");
  const [traces, setTraces] = useState<ApiTrace[]>([]);
  const [lastResult, setLastResult] = useState<string>("");

  const pushTrace = useCallback((t: Omit<ApiTrace, "at">) => {
    setTraces((prev) => [{ at: nowStamp(), ...t }, ...prev].slice(0, 12));
  }, []);

  const refreshList = useCallback(async () => {
    setLoading(true);
    try {
      const res = await fetchPendingReviewInbox(20);
      const list = res.data?.items || [];
      setItems(list);
      pushTrace({
        method: "GET",
        path: "/workflow/pending-reviews",
        ok: true,
        detail: `waiting_human × ${list.length}`
      });
    } catch (err: unknown) {
      const detail =
        (err as { response?: { data?: { detail?: string } } })?.response?.data?.detail ||
        (err instanceof Error ? err.message : "加载失败");
      pushTrace({
        method: "GET",
        path: "/workflow/pending-reviews",
        ok: false,
        detail: String(detail)
      });
      message.error(String(detail));
    } finally {
      setLoading(false);
    }
  }, [pushTrace]);

  useEffect(() => {
    void refreshList();
  }, [refreshList]);

  const openDetail = async (item: PendingItem) => {
    setActing(true);
    try {
      const res = await fetchPendingReview(item.task_id);
      const data = res.data || {};
      const merged: PendingItem = {
        ...item,
        workflow_id: String(data.workflow_id || item.workflow_id),
        draft: String(data.draft ?? item.draft ?? ""),
        email_id: data.email_id ?? item.email_id,
        email_subject: data.email_subject ?? item.email_subject,
        draft_email_id: data.draft_email_id ?? item.draft_email_id,
        require_reason: Boolean(data.require_reason ?? item.require_reason ?? true),
        paused_node_id: data.paused_node_id ?? item.paused_node_id,
        status: String(data.status || "waiting_human")
      };
      setActive(merged);
      setDraft(merged.draft || "");
      setComment("");
      setLastResult("");
      setView("detail");
      pushTrace({
        method: "GET",
        path: `/workflow/pending/${item.task_id}`,
        ok: true,
        detail: `draft_email_id=${merged.draft_email_id ?? "null"} · node=${merged.paused_node_id || "-"}`
      });
    } catch (err: unknown) {
      const detail =
        (err as { response?: { data?: { detail?: string } } })?.response?.data?.detail ||
        (err instanceof Error ? err.message : "任务已失效");
      pushTrace({
        method: "GET",
        path: `/workflow/pending/${item.task_id}`,
        ok: false,
        detail: String(detail)
      });
      message.error(`无法打开：${detail}`);
      await refreshList();
    } finally {
      setActing(false);
    }
  };

  const decide = async (decision: "approve" | "reject") => {
    if (!active) return;
    if (decision === "reject" && active.require_reason && !comment.trim()) {
      message.warning("驳回须填写原因（require_reason=true）");
      return;
    }
    setActing(true);
    setLastResult("");
    try {
      const res = await resumeWorkflowReview(active.workflow_id, {
        task_id: active.task_id,
        decision,
        draft,
        comment: comment.trim() || undefined,
        reviewer: accountEmail
      });
      const status = String(res?.data?.status || "done");
      pushTrace({
        method: "POST",
        path: `/workflow/${active.workflow_id}/resume`,
        ok: true,
        detail: `decision=${decision} → status=${status}（含 claim 幂等）`
      });

      // 回读 run 详情，证明与 PC 历史同源
      try {
        const detail = await fetchWorkflowRunDetail(active.task_id);
        const runStatus = String(detail?.data?.status || "");
        pushTrace({
          method: "GET",
          path: `/workflow/runs/${active.task_id}`,
          ok: true,
          detail: `PC 历史同源 status=${runStatus || status}`
        });
        setLastResult(
          `${decision === "approve" ? "已通过" : "已驳回"} · run.status=${runStatus || status} · 可在 PC「工作流历史」核对同一 task_id`
        );
      } catch {
        setLastResult(
          `${decision === "approve" ? "已通过" : "已驳回"} · 流程已 resume，请到 PC 工作流历史查看 ${active.task_id}`
        );
      }

      message.success(decision === "approve" ? "审核通过，流程已继续" : "已驳回，流程已按分支继续");
      await refreshList();
    } catch (err: unknown) {
      const detail =
        (err as { response?: { data?: { detail?: string } } })?.response?.data?.detail ||
        (err instanceof Error ? err.message : "resume 失败");
      pushTrace({
        method: "POST",
        path: `/workflow/${active.workflow_id}/resume`,
        ok: false,
        detail: String(detail)
      });
      message.error(String(detail));
    } finally {
      setActing(false);
    }
  };

  const techLines = useMemo(() => {
    if (!active) return [];
    return [
      `task_id = ${active.task_id}`,
      `workflow_id = ${active.workflow_id}`,
      `status = ${active.status}`,
      `paused_node = ${active.paused_node_id || "-"}`,
      `draft_email_id = ${active.draft_email_id ?? "null"}`,
      `source_email_id = ${active.email_id ?? "null"}`
    ];
  }, [active]);

  return (
    <div className="mrev-stage">
      <aside className="mrev-rail">
        <div className="mrev-eyebrow">Hard Demo · Real API</div>
        <h1>移动决策端</h1>
        <p className="mrev-lead">
          不是静态 UI。列表 / 详情 / 通过驳回全部打本地 FastAPI：pending-reviews → pending →
          resume（claim 幂等）→ runs 回读，与 PC 工作流历史同一套 WorkflowRun。
        </p>
        <ol className="mrev-steps">
          <li>PC 邮件页触发「智能处理」直到 waiting_human</li>
          <li>本页刷新出现待审任务</li>
          <li>手机壳内通过/驳回，再回 PC 历史核对 task_id</li>
        </ol>
        <div className="mrev-links">
          <Link to="/email">去邮件页造数 →</Link>
          <Link to="/workflow">去工作流画布 →</Link>
        </div>
      </aside>

      <div className="mrev-phone">
        <div className="mrev-phone-inner">
          <div className="mrev-notch" />
          <header className="mrev-top">
            <div>
              <div className="mrev-title">{view === "list" ? "待审任务" : "人审闸门"}</div>
              <div className="mrev-sub">{accountEmail}</div>
            </div>
            <button type="button" className="mrev-refresh" disabled={loading || acting} onClick={() => void refreshList()}>
              {loading ? "…" : "刷新"}
            </button>
          </header>

          {view === "list" ? (
            <div className="mrev-body">
              <div className="mrev-banner">
                <b>GET /workflow/pending-reviews</b>
                <span>status = waiting_human</span>
              </div>
              {items.length === 0 ? (
                <div className="mrev-empty">
                  当前没有待审任务。
                  <br />
                  请先在 PC 邮件页对一封信点「智能处理」，跑到人工审核后再刷新。
                </div>
              ) : (
                items.map((item) => (
                  <button
                    key={item.task_id}
                    type="button"
                    className="mrev-card"
                    disabled={acting}
                    onClick={() => void openDetail(item)}
                  >
                    <div className="mrev-card-kicker">{item.name || "工作流"}</div>
                    <div className="mrev-card-title">
                      {item.email_subject || item.draft?.slice(0, 36) || item.task_id}
                    </div>
                    <div className="mrev-card-meta">
                      task={item.task_id}
                      {item.draft_email_id != null ? ` · draft#${item.draft_email_id}` : ""}
                    </div>
                  </button>
                ))
              )}
            </div>
          ) : (
            <div className="mrev-body">
              <button type="button" className="mrev-back" onClick={() => setView("list")}>
                ← 返回列表
              </button>
              <div className="mrev-banner">
                <b>POST /workflow/&#123;id&#125;/resume</b>
                <span>claim → human_review 续跑</span>
              </div>
              <label className="mrev-label">可编辑草稿（写入 resume.draft）</label>
              <textarea
                className="mrev-draft"
                value={draft}
                onChange={(e) => setDraft(e.target.value)}
                disabled={acting || Boolean(lastResult)}
              />
              <label className="mrev-label">驳回原因</label>
              <input
                className="mrev-input"
                value={comment}
                onChange={(e) => setComment(e.target.value)}
                placeholder={active?.require_reason ? "驳回必填" : "选填"}
                disabled={acting || Boolean(lastResult)}
              />
              <div className="mrev-tech">
                {techLines.map((line) => (
                  <div key={line}>{line}</div>
                ))}
              </div>
              {lastResult ? (
                <div className="mrev-done">{lastResult}</div>
              ) : (
                <div className="mrev-actions">
                  <button type="button" className="mrev-btn danger" disabled={acting} onClick={() => void decide("reject")}>
                    驳回
                  </button>
                  <button type="button" className="mrev-btn primary" disabled={acting} onClick={() => void decide("approve")}>
                    通过并继续
                  </button>
                </div>
              )}
              {active?.draft_email_id != null && (
                <Link className="mrev-pc-link" to={`/email?folder=drafts&id=${active.draft_email_id}`}>
                  在 PC 打开对应草稿 #{String(active.draft_email_id)} →
                </Link>
              )}
            </div>
          )}
        </div>
      </div>

      <aside className="mrev-rail mrev-rail-right">
        <div className="mrev-trace-title">实时 API Trace</div>
        <div className="mrev-trace-list">
          {traces.length === 0 ? (
            <div className="mrev-empty">操作后在此显示请求</div>
          ) : (
            traces.map((t, i) => (
              <div key={`${t.at}-${i}`} className={`mrev-trace ${t.ok ? "ok" : "bad"}`}>
                <div className="mrev-trace-head">
                  <span>{t.method}</span>
                  <span>{t.at}</span>
                </div>
                <div className="mrev-trace-path">{t.path}</div>
                <div className="mrev-trace-detail">{t.detail}</div>
              </div>
            ))
          )}
        </div>
      </aside>
    </div>
  );
}
