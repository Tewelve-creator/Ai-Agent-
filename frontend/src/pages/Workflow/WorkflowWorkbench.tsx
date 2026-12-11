import { useCallback, useEffect, useRef, useState } from "react";
import { useNavigate } from "react-router-dom";
import { Button, Input, Modal, Space, Table, Tag, Typography, message } from "antd";
import type { ColumnsType } from "antd/es/table";
import {
  CheckOutlined,
  CloseOutlined,
  MailOutlined,
  ReloadOutlined,
  SettingOutlined
} from "@ant-design/icons";
import {
  ackReviewResult,
  fetchObserveRuns,
  fetchPendingReview,
  fetchPendingReviewInbox,
  fetchReviewResults,
  resumeWorkflowReview,
  type ReviewResultNotice
} from "../../services/workflow";
import { useAuthStore } from "../../stores/auth";

type PendingItem = {
  run_id: string;
  task_id: string;
  workflow_id: string;
  name: string;
  status: string;
  draft?: string;
  email_id?: number | string | null;
  email_subject?: string | null;
  draft_email_id?: number | string | null;
  require_reason?: boolean;
  created_at?: string | null;
};

type RunItem = {
  run_id: string;
  task_id: string;
  workflow_id: string;
  name: string;
  status: string;
  log_count: number;
  started_at?: string | null;
  finished_at?: string | null;
  created_at?: string | null;
};

const STATUS_COLOR: Record<string, string> = {
  success: "green",
  failed: "red",
  waiting_human: "gold",
  running: "blue",
  queued: "default"
};

const STATUS_LABEL: Record<string, string> = {
  success: "成功",
  failed: "失败",
  waiting_human: "待人工审核",
  running: "运行中",
  queued: "排队中"
};

function formatWorkbenchError(err: unknown, fallback: string): string {
  const ax = err as {
    response?: { data?: { detail?: unknown; message?: string }; status?: number };
    message?: string;
    code?: string;
  };
  const detail = ax.response?.data?.detail ?? ax.response?.data?.message;
  if (typeof detail === "string" && detail && detail !== "Validation failed") return detail;
  if (Array.isArray(detail) && detail[0]?.msg) return String(detail[0].msg);
  if (ax.message === "Network Error" || ax.code === "ERR_NETWORK") {
    return "无法连接服务（请确认前端 npm run dev 与后端 :8000 均已启动）";
  }
  return fallback;
}

function formatTime(iso?: string | null) {
  if (!iso) return "—";
  try {
    const raw = String(iso).trim();
    // 无时区后缀的历史 UTC 时间，按 UTC 解析后再转本地展示
    const normalized =
      /Z$|[+-]\d{2}:?\d{2}$/.test(raw) ? raw : raw.replace(" ", "T") + "Z";
    return new Date(normalized).toLocaleString("zh-CN", {
      hour12: false,
      timeZone: "Asia/Shanghai"
    });
  } catch {
    return iso;
  }
}

type Props = {
  onOpenStudio?: () => void;
};

export default function WorkflowWorkbench({ onOpenStudio }: Props) {
  const navigate = useNavigate();
  const reviewer = useAuthStore((s) => s.user?.email || s.user?.name || "reviewer");
  const [loading, setLoading] = useState(false);
  const [pending, setPending] = useState<PendingItem[]>([]);
  const [runs, setRuns] = useState<RunItem[]>([]);
  const [acting, setActing] = useState(false);
  const [reviewOpen, setReviewOpen] = useState(false);
  const [active, setActive] = useState<PendingItem | null>(null);
  const [draft, setDraft] = useState("");
  const [comment, setComment] = useState("");
  const [mobileReturns, setMobileReturns] = useState<ReviewResultNotice[]>([]);
  const silentRef = useRef(false);
  const lastLocalResumeRef = useRef<{ at: number; taskId: string } | null>(null);

  const refresh = useCallback(async (silent = false) => {
    if (!silent) setLoading(true);
    silentRef.current = silent;
    try {
      const [pendingRes, runsRes] = await Promise.all([
        fetchPendingReviewInbox(30),
        fetchObserveRuns(20)
      ]);
      setPending(pendingRes.data?.items ?? []);
      setRuns(runsRes.data?.items ?? []);
    } catch {
      if (!silentRef.current) message.error("加载待审/运行列表失败");
    } finally {
      if (!silent) setLoading(false);
    }
  }, []);

  const pollMobileReturns = useCallback(async () => {
    try {
      const res = await fetchReviewResults(true);
      const items = res.data?.items ?? [];
      if (!items.length) return;

      for (const it of items) {
        const local = lastLocalResumeRef.current;
        const justDidLocal =
          !!local &&
          local.taskId === it.task_id &&
          Date.now() - local.at < 8000;
        if (!justDidLocal) {
          const label = it.decision_label || (it.decision === "reject" ? "驳回" : "通过");
          const title = it.subject || it.title || it.task_id;
          const fromPhone = it.source === "mobile";
          if (it.decision === "reject") {
            message.warning(`${fromPhone ? "手机端" : "已"}驳回：${title}`);
          } else {
            message.success(`${fromPhone ? "手机端已" : "已"}${label}：${title}`);
          }
          setMobileReturns((prev) => {
            const merged = [it, ...prev];
            const seen = new Set<string>();
            return merged
              .filter((x) => {
                if (seen.has(x.id)) return false;
                seen.add(x.id);
                return true;
              })
              .slice(0, 8);
          });
        }
        await ackReviewResult(it.id).catch(() => null);
      }

      await refresh(true);
      setActive((cur) => {
        if (cur && items.some((x) => x.task_id === cur.task_id)) {
          setReviewOpen(false);
          return null;
        }
        return cur;
      });
    } catch {
      /* 轮询失败时安静跳过 */
    }
  }, [refresh]);
  useEffect(() => {
    void refresh();
  }, [refresh]);

  useEffect(() => {
    const timer = window.setInterval(() => {
      void refresh(true);
      void pollMobileReturns();
    }, 4000);
    void pollMobileReturns();
    return () => window.clearInterval(timer);
  }, [refresh, pollMobileReturns]);

  const openReview = async (item: PendingItem) => {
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
        require_reason: Boolean(data.require_reason ?? item.require_reason)
      };
      setActive(merged);
      setDraft(merged.draft || "");
      setComment("");
      setReviewOpen(true);
    } catch {
      message.error("加载待审详情失败");
    } finally {
      setActing(false);
    }
  };

  const handleResume = async (decision: "approve" | "reject") => {
    if (!active) return;
    if (decision === "reject" && active.require_reason && !comment.trim()) {
      message.warning("驳回需要填写原因");
      return;
    }
    setActing(true);
    try {
      await resumeWorkflowReview(active.workflow_id, {
        task_id: active.task_id,
        decision,
        draft,
        comment: comment.trim() || undefined,
        reviewer
      });
      lastLocalResumeRef.current = { at: Date.now(), taskId: active.task_id };
      message.success(decision === "approve" ? "已通过，流程继续" : "已驳回");
      setReviewOpen(false);
      setActive(null);
      await refresh();
    } catch (err: unknown) {
      message.error(formatWorkbenchError(err, "操作失败"));
    } finally {
      setActing(false);
    }
  };

  const pendingColumns: ColumnsType<PendingItem> = [
    {
      title: "流程 / 邮件",
      key: "name",
      render: (_, row) => (
        <div>
          <div className="font-medium text-slate-800">{row.name || "未命名流程"}</div>
          <div className="text-xs text-slate-400 truncate max-w-[320px]">
            {row.email_subject || row.task_id}
          </div>
        </div>
      )
    },
    {
      title: "状态",
      dataIndex: "status",
      width: 120,
      render: (s: string) => <Tag color={STATUS_COLOR[s] || "default"}>{STATUS_LABEL[s] || s}</Tag>
    },
    {
      title: "时间",
      dataIndex: "created_at",
      width: 170,
      render: formatTime
    },
    {
      title: "操作",
      key: "actions",
      width: 160,
      render: (_, row) => (
        <Space size="small">
          <Button size="small" type="primary" onClick={() => void openReview(row)}>
            审核
          </Button>
          {row.draft_email_id ? (
            <Button
              size="small"
              icon={<MailOutlined />}
              onClick={() => navigate(`/email?folder=drafts&id=${row.draft_email_id}`)}
            >
              草稿
            </Button>
          ) : null}
        </Space>
      )
    }
  ];

  const runColumns: ColumnsType<RunItem> = [
    {
      title: "流程",
      dataIndex: "name",
      render: (name: string, row) => (
        <div>
          <div className="font-medium text-slate-800">{name || "未命名"}</div>
          <div className="text-xs text-slate-400">{row.task_id.slice(0, 16)}…</div>
        </div>
      )
    },
    {
      title: "状态",
      dataIndex: "status",
      width: 120,
      render: (s: string) => <Tag color={STATUS_COLOR[s] || "default"}>{STATUS_LABEL[s] || s}</Tag>
    },
    {
      title: "日志",
      dataIndex: "log_count",
      width: 80
    },
    {
      title: "开始",
      dataIndex: "started_at",
      width: 170,
      render: formatTime
    }
  ];

  return (
    <div className="flex-1 min-h-0 overflow-y-auto px-4 py-4 space-y-4">
      <div className="rounded-xl border border-slate-200 bg-white px-4 py-3 flex flex-wrap items-center justify-between gap-3">
        <div>
          <Typography.Title level={5} className="!mb-0">
            待审与运行工作台
          </Typography.Title>
          <div className="text-xs text-slate-400 mt-1">
            处理人工审核节点、查看运行结果；移动端审完后会自动回传并刷新
          </div>
        </div>
        <Space wrap>
          <Button icon={<ReloadOutlined />} loading={loading} onClick={() => void refresh()}>
            刷新
          </Button>
          <Button icon={<MailOutlined />} onClick={() => navigate("/email?folder=drafts")}>
            邮件草稿箱
          </Button>
          <Button icon={<SettingOutlined />} onClick={onOpenStudio}>
            流程配置
          </Button>
        </Space>
      </div>

      <div className="rounded-xl border border-amber-100 bg-amber-50/40 px-4 py-3">
        <div className="flex items-center justify-between mb-2">
          <div className="text-sm font-semibold text-amber-900">
            待人工审核 · {pending.length}
          </div>
        </div>
        <Table
          rowKey="task_id"
          size="small"
          loading={loading}
          columns={pendingColumns}
          dataSource={pending}
          pagination={false}
          locale={{ emptyText: "暂无待审任务。可从邮件页点「智能处理」触发流程。" }}
        />
      </div>

      {mobileReturns.length > 0 ? (
        <div className="rounded-xl border border-emerald-100 bg-emerald-50/50 px-4 py-3">
          <div className="text-sm font-semibold text-emerald-900 mb-2">移动端回传</div>
          <div className="space-y-2">
            {mobileReturns.map((it) => (
              <div
                key={it.id}
                className="flex flex-wrap items-center justify-between gap-2 text-sm bg-white/80 rounded-lg px-3 py-2 border border-emerald-100"
              >
                <div className="min-w-0">
                  <div className="font-medium text-slate-800 truncate">
                    {it.subject || it.title || it.task_id}
                  </div>
                  <div className="text-xs text-slate-400">
                    {(it.source === "mobile" ? "手机" : "本地")} · {it.reviewer || "审核人"} ·{" "}
                    {formatTime(it.at)}
                  </div>
                </div>
                <Tag color={it.decision === "reject" ? "error" : "success"}>
                  {it.decision_label || it.decision}
                </Tag>
              </div>
            ))}
          </div>
        </div>
      ) : null}

      <div className="rounded-xl border border-slate-200 bg-white px-4 py-3">
        <div className="text-sm font-semibold text-slate-800 mb-2">最近运行</div>
        <Table
          rowKey="task_id"
          size="small"
          loading={loading}
          columns={runColumns}
          dataSource={runs}
          pagination={false}
          locale={{ emptyText: "暂无运行记录" }}
        />
      </div>

      <Modal
        open={reviewOpen}
        title={active ? `审核 · ${active.name}` : "审核"}
        onCancel={() => setReviewOpen(false)}
        width={720}
        footer={
          <Space>
            <Button
              danger
              icon={<CloseOutlined />}
              loading={acting}
              onClick={() => void handleResume("reject")}
            >
              驳回
            </Button>
            <Button
              type="primary"
              icon={<CheckOutlined />}
              loading={acting}
              onClick={() => void handleResume("approve")}
            >
              通过
            </Button>
          </Space>
        }
      >
        {active?.email_subject ? (
          <div className="text-xs text-slate-500 mb-2">来信：{active.email_subject}</div>
        ) : null}
        <Typography.Paragraph type="secondary" className="!mb-2 text-xs">
          可直接改稿后通过；也可先去邮件草稿箱核对。
        </Typography.Paragraph>
        <Input.TextArea
          rows={12}
          value={draft}
          onChange={(e) => setDraft(e.target.value)}
          placeholder="回复草稿"
        />
        <Input.TextArea
          className="!mt-3"
          rows={2}
          value={comment}
          onChange={(e) => setComment(e.target.value)}
          placeholder={active?.require_reason ? "驳回原因（必填）" : "审核意见（可选）"}
        />
      </Modal>
    </div>
  );
}
