import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { Link } from "react-router-dom";
import {
  Button,
  Checkbox,
  Dropdown,
  Empty,
  Input,
  Modal,
  Select,
  Space,
  message
} from "antd";
import type { InputRef } from "antd/es/input";
import {
  ArrowLeftOutlined,
  MoreOutlined,
  ReloadOutlined,
  SendOutlined,
  ThunderboltOutlined,
  VideoCameraOutlined
} from "@ant-design/icons";
import {
  aiParseDispatch,
  approveDispatch,
  cancelDispatch,
  claimDispatch,
  getDispatch,
  issueDispatch,
  listDispatches,
  listIssueTargets,
  postDispatchMessage,
  reassignDispatch,
  returnDispatch,
  seedDefenseDemo,
  startDispatch,
  submitDispatchForReview,
  type DispatchItem,
  type DispatchTimelineItem,
  type IssueTarget
} from "../../services/dispatch";
import { useAuthStore } from "../../stores/auth";
import { getOwnerId } from "../../utils/ownerId";
import { broadcastMeetingInvite } from "../../services/meetingInvites";
import { listWorkflowSummaries } from "../../services/workflow";
import "./dispatch-workbench.css";

type Box = "dispatched" | "active" | "all";
type TaskKind = "announce" | "assign" | "followup" | "urgent";
type IssueScope = "one" | "all";
type NarrowPane = "desk" | "thread";

type WorkflowOption = {
  workflow_id: string;
  name: string;
  node_count?: number;
};

const TASK_KINDS: {
  key: TaskKind;
  label: string;
  desc: string;
  title: string;
  description: string;
  priority: string;
  due_hours: number;
}[] = [
  {
    key: "announce",
    label: "通告",
    desc: "全员周知",
    title: "通告任务",
    description: "请查收通告并按要求办理。",
    priority: "high",
    due_hours: 8
  },
  {
    key: "assign",
    label: "交办",
    desc: "指定办理",
    title: "工作交办",
    description: "请按说明办理并及时回传进展。",
    priority: "normal",
    due_hours: 4
  },
  {
    key: "followup",
    label: "催办",
    desc: "跟进回传",
    title: "跟进催办",
    description: "请尽快跟进本事项并反馈结果。",
    priority: "high",
    due_hours: 4
  },
  {
    key: "urgent",
    label: "紧急",
    desc: "优先处理",
    title: "紧急事项",
    description: "紧急任务，请优先处理并同步进展。",
    priority: "high",
    due_hours: 2
  }
];

const KIND_LABEL: Record<string, string> = {
  announce: "通告",
  assign: "交办",
  followup: "催办",
  urgent: "紧急"
};

const STATUS_LABEL: Record<string, string> = {
  dispatched: "待接收",
  claimed: "已接收",
  in_progress: "办理中",
  in_review: "待验收",
  returned: "已退回",
  done: "已完成",
  rejected: "已驳回",
  cancelled: "已取消",
  expired: "已超时"
};

const BOXES: { key: Box; label: string }[] = [
  { key: "dispatched", label: "我交办的" },
  { key: "active", label: "办理中" },
  { key: "all", label: "全部" }
];

const NARROW_MQ = "(max-width: 1100px)";

function fmt(iso?: string | null) {
  if (!iso) return "—";
  try {
    const raw = String(iso).trim();
    const normalized = /Z$|[+-]\d{2}:?\d{2}$/.test(raw) ? raw : raw.replace(" ", "T") + "Z";
    return new Date(normalized).toLocaleString("zh-CN", {
      hour12: false,
      timeZone: "Asia/Shanghai"
    });
  } catch {
    return iso;
  }
}

function fmtShort(iso?: string | null) {
  if (!iso) return "";
  try {
    const raw = String(iso).trim();
    const normalized = /Z$|[+-]\d{2}:?\d{2}$/.test(raw) ? raw : raw.replace(" ", "T") + "Z";
    return new Date(normalized).toLocaleString("zh-CN", {
      month: "numeric",
      day: "numeric",
      hour: "2-digit",
      minute: "2-digit",
      hour12: false,
      timeZone: "Asia/Shanghai"
    });
  } catch {
    return "";
  }
}

function statusDot(status: string, overdue?: boolean) {
  if (overdue || status === "expired" || status === "rejected") return "is-bad";
  if (status === "done") return "is-ok";
  if (status === "cancelled") return "is-wait";
  if (["claimed", "in_progress", "in_review", "returned"].includes(status)) return "is-busy";
  return "is-wait";
}

export default function DispatchWorkbenchPage() {
  const user = useAuthStore((s) => s.user);
  const actorLabel = user?.name || user?.email || "PC用户";
  const currentOwnerId = getOwnerId();

  const utteranceRef = useRef<HTMLTextAreaElement>(null);
  const noteRef = useRef<InputRef>(null);
  const threadBodyRef = useRef<HTMLDivElement>(null);

  const [box, setBox] = useState<Box>("dispatched");
  const [items, setItems] = useState<DispatchItem[]>([]);
  const [loading, setLoading] = useState(false);
  const [acting, setActing] = useState(false);
  const [issuing, setIssuing] = useState(false);
  const [selectedId, setSelectedId] = useState<string | null>(null);
  const [detail, setDetail] = useState<DispatchItem | null>(null);
  const [note, setNote] = useState("");
  const [reassignOpen, setReassignOpen] = useState(false);
  const [reassignTarget, setReassignTarget] = useState("");
  const [reassignHours, setReassignHours] = useState(2);
  const [parsing, setParsing] = useState(false);
  const [advancedOpen, setAdvancedOpen] = useState(false);
  const [targets, setTargets] = useState<IssueTarget[]>([]);
  const [workflows, setWorkflows] = useState<WorkflowOption[]>([]);
  const [flashId, setFlashId] = useState<string | null>(null);
  const [isNarrow, setIsNarrow] = useState(
    () => typeof window !== "undefined" && window.matchMedia(NARROW_MQ).matches
  );
  const [narrowPane, setNarrowPane] = useState<NarrowPane>("desk");
  const [form, setForm] = useState({
    utterance: "",
    title: "",
    description: "",
    task_kind: "assign" as TaskKind,
    scope: "one" as IssueScope,
    target_owner_id: "",
    assignee_label: "小李专员",
    priority: "normal",
    due_hours: 4,
    workflow_id: "",
    start_workflow: false
  });

  const applyKindDefaults = (kind: TaskKind) => {
    const meta = TASK_KINDS.find((k) => k.key === kind) || TASK_KINDS[1];
    setForm((p) => ({
      ...p,
      task_kind: kind,
      title: p.utterance.trim() ? p.title : meta.title,
      description: p.utterance.trim() ? p.description : meta.description,
      priority: meta.priority,
      due_hours: meta.due_hours
    }));
  };

  const selectCard = (id: string) => {
    setSelectedId(id);
    if (isNarrow) setNarrowPane("thread");
  };

  const focusThreadAfterSend = useCallback(() => {
    window.setTimeout(() => {
      threadBodyRef.current?.scrollTo({
        top: threadBodyRef.current.scrollHeight,
        behavior: "smooth"
      });
      noteRef.current?.focus();
    }, 80);
  }, []);

  const loadWorkflowOptions = useCallback(async () => {
    try {
      const res = await listWorkflowSummaries();
      const list = (res.data || []).map((w) => ({
        workflow_id: w.workflow_id,
        name: w.name || w.workflow_id,
        node_count: w.node_count
      }));
      setWorkflows(list);
      return list;
    } catch {
      setWorkflows([]);
      return [] as WorkflowOption[];
    }
  }, []);

  const refresh = useCallback(
    async (preferId?: string | null) => {
      setLoading(true);
      try {
        const res = await listDispatches(box);
        const list = res.data?.items || [];
        setItems(list);
        setSelectedId((prev) => {
          const want = preferId || prev;
          if (want && list.some((x) => x.id === want)) return want;
          return list[0]?.id || null;
        });
      } catch (e: unknown) {
        message.error(e instanceof Error ? e.message : "加载失败");
        setItems([]);
      } finally {
        setLoading(false);
      }
    },
    [box]
  );

  useEffect(() => {
    void refresh();
  }, [refresh]);

  useEffect(() => {
    const mq = window.matchMedia(NARROW_MQ);
    const onChange = () => setIsNarrow(mq.matches);
    onChange();
    mq.addEventListener("change", onChange);
    return () => mq.removeEventListener("change", onChange);
  }, []);

  useEffect(() => {
    if (!flashId) return;
    const t = window.setTimeout(() => setFlashId(null), 1800);
    return () => window.clearTimeout(t);
  }, [flashId]);

  useEffect(() => {
    void listIssueTargets()
      .then((res) => {
        const list = res.data?.items || [];
        setTargets(list);
        if (list[0]) {
          setForm((p) => ({
            ...p,
            target_owner_id: p.target_owner_id || list[0].owner_id,
            assignee_label: p.assignee_label || list[0].label
          }));
        }
      })
      .catch(() => setTargets([]));
    void loadWorkflowOptions();
  }, [loadWorkflowOptions]);

  useEffect(() => {
    if (!selectedId) {
      setDetail(null);
      return;
    }
    let cancelled = false;
    void (async () => {
      try {
        const res = await getDispatch(selectedId);
        if (!cancelled) setDetail(res.data);
      } catch {
        if (!cancelled) setDetail(items.find((x) => x.id === selectedId) || null);
      }
    })();
    return () => {
      cancelled = true;
    };
  }, [selectedId, items]);

  useEffect(() => {
    if (!detail?.timeline?.length) return;
    threadBodyRef.current?.scrollTo({ top: threadBodyRef.current.scrollHeight });
  }, [detail?.id, detail?.timeline?.length]);

  const runAction = async (label: string, fn: () => Promise<{ data: DispatchItem }>) => {
    setActing(true);
    try {
      const res = await fn();
      setDetail(res.data);
      message.success(label);
      await refresh(res.data.id);
    } catch (e: unknown) {
      const ax = e as { response?: { data?: { detail?: string } } };
      const detailMsg =
        typeof ax?.response?.data?.detail === "string" ? ax.response.data.detail : null;
      message.error(detailMsg || (e instanceof Error ? e.message : "操作失败"));
    } finally {
      setActing(false);
    }
  };

  const onAiFill = async () => {
    const utterance = form.utterance.trim();
    if (!utterance) {
      message.warning("先输入一句话");
      return;
    }
    setParsing(true);
    try {
      const res = await aiParseDispatch(utterance);
      const d = res.data;
      setForm((prev) => ({
        ...prev,
        title: d.title || prev.title,
        description: d.description || prev.description,
        assignee_label: d.assignee_label || prev.assignee_label,
        priority: d.priority === "urgent" ? "high" : d.priority || prev.priority,
        due_hours: d.due_hours || prev.due_hours
      }));
      setAdvancedOpen(true);
      message.success(d.mode === "llm" ? "AI 已整理" : "已规则整理");
    } catch (e: unknown) {
      message.error(e instanceof Error ? e.message : "整理失败");
    } finally {
      setParsing(false);
    }
  };

  const onIssue = async () => {
    const kindMeta = TASK_KINDS.find((k) => k.key === form.task_kind) || TASK_KINDS[1];
    const title = form.title.trim() || form.utterance.trim() || kindMeta.title;
    if (!title) {
      message.warning("请先写一句话或标题");
      return;
    }
    if (form.scope === "one" && !form.target_owner_id && !targets.length) {
      message.warning("下发对象加载中，请稍后再试");
      return;
    }
    const startWf = !!form.workflow_id && form.start_workflow;
    setIssuing(true);
    if (startWf) {
      message.loading({ content: "正在发出交办并排队启动工作流…", key: "dwb-issue", duration: 0 });
    }
    try {
      const res = await issueDispatch({
        task_kind: form.task_kind,
        scope: form.scope,
        target_owner_id: form.scope === "one" ? form.target_owner_id : undefined,
        title,
        description:
          form.description.trim() ||
          (form.utterance ? `PC交办：${form.utterance}` : kindMeta.description),
        priority: form.priority,
        due_hours: form.due_hours,
        dispatcher_label: actorLabel,
        assignee_label: form.assignee_label,
        workflow_id: form.workflow_id || undefined,
        start_workflow: startWf
      });
      const n = res.data.target_count || 0;
      const wf = res.data.workflow as
        | {
            error?: string;
            started?: boolean;
            async?: boolean;
            workflow_name?: string;
            workflow_id?: string;
          }
        | undefined;
      const baseMsg =
        form.scope === "all"
          ? `已全体下发「${res.data.title}」→ ${n} 人`
          : `已单独下发「${res.data.title}」`;
      message.destroy("dwb-issue");
      if (wf?.error) message.warning(`${baseMsg}；工作流未启动：${wf.error}`);
      else if (wf?.started && wf?.async)
        message.success(`${baseMsg}；工作流「${wf.workflow_name || wf.workflow_id}」已在后台启动`);
      else if (wf?.started)
        message.success(`${baseMsg}；已启动工作流「${wf.workflow_name || wf.workflow_id}」`);
      else if (wf?.workflow_id) message.success(`${baseMsg}；已关联工作流`);
      else message.success(baseMsg);

      const firstId = res.data.items?.[0]?.id || null;
      setForm((p) => ({
        ...p,
        utterance: "",
        title: kindMeta.title,
        description: kindMeta.description
      }));
      setAdvancedOpen(false);
      if (firstId) {
        setFlashId(firstId);
        setSelectedId(firstId);
      }
      if (box !== "dispatched") setBox("dispatched");
      else await refresh(firstId);
      if (isNarrow) setNarrowPane("thread");
      focusThreadAfterSend();
    } catch (e: unknown) {
      message.destroy("dwb-issue");
      const ax = e as { response?: { data?: { detail?: string } }; code?: string };
      const timedOut = ax?.code === "ECONNABORTED" || /timeout/i.test(String(e));
      message.error(
        timedOut
          ? "请求超时。若已勾选「立即启动」，请取消勾选后再试，或稍等后台跑完再刷新"
          : ax?.response?.data?.detail || (e instanceof Error ? e.message : "下发失败")
      );
    } finally {
      setIssuing(false);
    }
  };

  const onSendNote = async () => {
    if (!detail || !note.trim()) return;
    setActing(true);
    try {
      const res = await postDispatchMessage(detail.id, {
        text: note.trim(),
        actor_label: actorLabel,
        actor_role: detail.dispatcher_id === currentOwnerId ? "boss" : "staff"
      });
      setDetail(res.data);
      setNote("");
      message.success("已留言");
      focusThreadAfterSend();
    } catch (e: unknown) {
      message.error(e instanceof Error ? e.message : "留言失败");
    } finally {
      setActing(false);
    }
  };

  const onShareMeetingDemo = async () => {
    if (!detail) return;
    setActing(true);
    try {
      const code = String(Math.floor(100000000 + Math.random() * 900000000));
      const res = await postDispatchMessage(detail.id, {
        kind: "meeting",
        text: `请准时参加「${detail.title}」对齐会`,
        actor_label: actorLabel,
        actor_role: detail.dispatcher_id === currentOwnerId ? "boss" : "staff",
        meeting: {
          meeting_code: code,
          join_url: `/calendar?tab=video&code=${code}`,
          room_name: `demo_${code}`,
          title: `${detail.title} · 视频对齐`
        }
      });
      setDetail(res.data);
      message.success(`已分享会议号 ${code}`);
      focusThreadAfterSend();
    } catch (e: unknown) {
      message.error(e instanceof Error ? e.message : "分享失败");
    } finally {
      setActing(false);
    }
  };

  const timeline: DispatchTimelineItem[] = detail?.timeline || [];
  const isDispatcher = !!detail && detail.dispatcher_id === currentOwnerId;
  const isAssignee =
    !!detail &&
    (detail.assignee_owner_id === currentOwnerId ||
      (!detail.assignee_owner_id && detail.status === "dispatched"));

  const openReassign = () => {
    const first = targets[0];
    setReassignTarget(first?.owner_id || "");
    setReassignHours(2);
    setReassignOpen(true);
  };

  const confirmReassign = async () => {
    if (!detail) return;
    const target = targets.find((item) => item.owner_id === reassignTarget);
    if (!target) {
      message.warning("请选择新的经办人");
      return;
    }
    await runAction("已改派并通知新经办人", () =>
      reassignDispatch(detail.id, {
        assignee_label: target.label,
        assignee_owner_id: target.owner_id,
        extend_hours: reassignHours
      })
    );
    setReassignOpen(false);
  };

  const targetHint = useMemo(() => {
    if (form.scope === "all") {
      return `演示下属 · ${Math.max(targets.length, 1)} 人各收一条`;
    }
    const hit = targets.find((t) => t.owner_id === form.target_owner_id);
    return hit ? `${hit.label}${hit.title ? ` · ${hit.title}` : ""}` : "选择下属";
  }, [form.scope, form.target_owner_id, targets]);

  const moreMenu = {
    items: [
      {
        key: "meeting",
        label: "下发会议号给全体下属",
        onClick: () => {
          void (async () => {
            setActing(true);
            try {
              const code = String(Math.floor(100000000 + Math.random() * 900000000));
              const res = await broadcastMeetingInvite({
                title: "内部即时会议",
                text: "总经理/主管发起即时会，请尽快入会",
                meeting_code: code,
                join_url: `/calendar?tab=video&code=${code}`,
                from_label: actorLabel || "上级",
                scope: "all_demo_staff"
              });
              message.success(
                `已下发会议号 ${res.data.meeting_code} → ${res.data.target_count} 名下属`
              );
            } catch (e: unknown) {
              message.error(e instanceof Error ? e.message : "下发失败");
            } finally {
              setActing(false);
            }
          })();
        }
      },
      {
        key: "seed",
        label: "灌入答辩数据",
        onClick: () => {
          void (async () => {
            setActing(true);
            try {
              const ownerId = getOwnerId();
              const res = await seedDefenseDemo({
                boss_owner_id: ownerId,
                staff_owner_id: "",
                boss_label: actorLabel || "王主管",
                staff_label: "小李专员",
                replace: true
              });
              message.success(`已灌入 ${(res.data?.dispatches || []).length} 条答辩交办`);
              setBox("all");
              await refresh();
            } catch (e: unknown) {
              message.error(e instanceof Error ? e.message : "灌入失败");
            } finally {
              setActing(false);
            }
          })();
        }
      },
      {
        key: "mobile",
        label: <Link to="/m/dispatch">打开移动 IM 演示</Link>
      }
    ]
  };

  const showDesk = !isNarrow || narrowPane === "desk";
  const showThread = !isNarrow || narrowPane === "thread";

  const renderTimelineMsg = (m: DispatchTimelineItem) => {
    const align =
      m.side === "system"
        ? "sys"
        : m.side === "boss"
          ? "mine"
          : m.side === "ai"
            ? "ai"
            : "theirs";
    const isUrge = m.kind === "urge";
    const meeting = m.meeting;

    if (align === "sys") {
      return (
        <div key={m.id} className="dwb-msg dwb-msg-sys">
          <div className="dwb-sys">{m.text}</div>
        </div>
      );
    }

    return (
      <div key={m.id} className={`dwb-msg dwb-msg-${align}`}>
        <div className="dwb-bubble-wrap">
          {align === "theirs" || align === "ai" ? (
            <div className="dwb-msg-name">{m.actor_label}</div>
          ) : null}
          {meeting?.meeting_code ? (
            <div className={`dwb-meet is-${align}`}>
              <div className="dwb-meet-top">
                <VideoCameraOutlined />
                <span>{meeting.title || "视频对齐"}</span>
              </div>
              <div className="dwb-meet-code">{meeting.meeting_code}</div>
              {meeting.join_url ? (
                <Link className="dwb-meet-link" to={meeting.join_url}>
                  进入会议 →
                </Link>
              ) : null}
              {m.text ? <p className="dwb-meet-note">{m.text}</p> : null}
            </div>
          ) : (
            <div className={`dwb-bubble is-${align} ${isUrge ? "is-urge" : ""}`}>
              {isUrge ? <span className="dwb-urge-tag">催办</span> : null}
              {m.text}
            </div>
          )}
          {m.at_label ? <div className="dwb-msg-time">{m.at_label}</div> : null}
        </div>
      </div>
    );
  };

  return (
    <div
      className={`dwb ${isNarrow ? "is-narrow" : ""}`}
      data-pane={isNarrow ? narrowPane : "wide"}
    >
      <header className="dwb-top">
        <div>
          <h1 className="dwb-title">任务交办</h1>
          <p className="dwb-sub">写一句话发出去 · 当前 {actorLabel}</p>
        </div>
        <Space wrap>
          {isNarrow ? (
            <div className="dwb-pane-switch" role="tablist" aria-label="视图切换">
              <button
                type="button"
                role="tab"
                aria-selected={narrowPane === "desk"}
                className={`dwb-pane-btn ${narrowPane === "desk" ? "is-on" : ""}`}
                onClick={() => setNarrowPane("desk")}
              >
                派发
              </button>
              <button
                type="button"
                role="tab"
                aria-selected={narrowPane === "thread"}
                className={`dwb-pane-btn ${narrowPane === "thread" ? "is-on" : ""}`}
                onClick={() => setNarrowPane("thread")}
              >
                会话
              </button>
            </div>
          ) : null}
          <Button icon={<ReloadOutlined />} onClick={() => void refresh()} loading={loading}>
            刷新
          </Button>
          <Dropdown menu={moreMenu} trigger={["click"]}>
            <Button icon={<MoreOutlined />}>更多</Button>
          </Dropdown>
        </Space>
      </header>

      <div className="dwb-grid">
        {showDesk ? (
          <>
            <aside className="dwb-rail">
              <div className="dwb-chips">
                {BOXES.map((b) => (
                  <button
                    key={b.key}
                    type="button"
                    className={`dwb-chip ${box === b.key ? "is-on" : ""}`}
                    onClick={() => {
                      setSelectedId(null);
                      setBox(b.key);
                    }}
                  >
                    {b.label}
                  </button>
                ))}
              </div>
              <div data-coach="dispatch-list" className="dwb-list">
                {loading && items.length === 0 ? (
                  <div className="dwb-empty">加载中…</div>
                ) : items.length === 0 ? (
                  <div className="dwb-empty">暂无交办，在中间写一句发出</div>
                ) : (
                  items.map((row) => (
                    <button
                      key={row.id}
                      type="button"
                      className={`dwb-card ${selectedId === row.id ? "is-on" : ""} ${
                        flashId === row.id ? "is-flash" : ""
                      }`}
                      onClick={() => selectCard(row.id)}
                    >
                      <div className="dwb-card-top">
                        <span className={`dwb-dot ${statusDot(row.status, row.overdue)}`} />
                        <span className="dwb-card-status">
                          {STATUS_LABEL[row.status] || row.status}
                          {row.overdue ? " · 超时" : ""}
                        </span>
                        {row.task_kind && KIND_LABEL[row.task_kind] ? (
                          <span className="dwb-card-kind">{KIND_LABEL[row.task_kind]}</span>
                        ) : null}
                      </div>
                      <div className="dwb-card-title">{row.title}</div>
                      <div className="dwb-card-meta">
                        → {row.assignee_label || "经办"}
                        {row.due_at ? ` · ${fmtShort(row.due_at)}` : ""}
                      </div>
                    </button>
                  ))
                )}
              </div>
            </aside>

            <section className="dwb-compose">
              <div className="dwb-compose-hero">
                <span className="dwb-compose-kicker">派发台</span>
                <p className="dwb-compose-lead">选人 · 选类型 · 说一句 · 发出</p>
              </div>

              <div data-coach="dispatch-person" className="dwb-compose-head">
                <span className="dwb-label">发给谁</span>
                <div className="dwb-scope">
                  <button
                    type="button"
                    className={`dwb-chip ${form.scope === "one" ? "is-on" : ""}`}
                    onClick={() => setForm((p) => ({ ...p, scope: "one" }))}
                  >
                    单独
                  </button>
                  <button
                    type="button"
                    className={`dwb-chip ${form.scope === "all" ? "is-on" : ""}`}
                    onClick={() => setForm((p) => ({ ...p, scope: "all" }))}
                  >
                    全体
                  </button>
                </div>
                {form.scope === "one" ? (
                  <Select
                    className="dwb-target-select"
                    showSearch
                    optionFilterProp="label"
                    placeholder={targets.length ? "选择下属工作人员" : "加载下属…"}
                    loading={!targets.length}
                    value={form.target_owner_id || undefined}
                    options={targets.map((t) => ({
                      value: t.owner_id,
                      label: t.title ? `${t.label} · ${t.title}` : t.label
                    }))}
                    onChange={(v) => {
                      const hit = targets.find((t) => t.owner_id === v);
                      setForm((p) => ({
                        ...p,
                        target_owner_id: v,
                        assignee_label: hit?.label || p.assignee_label
                      }));
                    }}
                  />
                ) : (
                  <div className="dwb-all-hint">{targetHint}</div>
                )}
              </div>

              <div className="dwb-compose-head">
                <span className="dwb-label">类型</span>
                <div className="dwb-kinds">
                  {TASK_KINDS.map((k) => (
                    <button
                      key={k.key}
                      type="button"
                      className={`dwb-kind ${form.task_kind === k.key ? "is-on" : ""}`}
                      onClick={() => applyKindDefaults(k.key)}
                    >
                      <strong>{k.label}</strong>
                      <em>{k.desc}</em>
                    </button>
                  ))}
                </div>
              </div>

              <div className="dwb-editor">
                <textarea data-coach="dispatch-input"
                  ref={utteranceRef}
                  className="dwb-textarea"
                  rows={5}
                  value={form.utterance}
                  placeholder="一句话交办，例如：今天务必让小李跟进华东报价，4小时内回传"
                  onChange={(e) => setForm((p) => ({ ...p, utterance: e.target.value }))}
                  onKeyDown={(e) => {
                    if (e.key === "Enter" && (e.ctrlKey || e.metaKey)) {
                      e.preventDefault();
                      void onIssue();
                    }
                  }}
                />
              </div>

              <div className="dwb-compose-foot">
                <div className="dwb-editor-bar">
                  <Button
                    size="small"
                    icon={<ThunderboltOutlined />}
                    loading={parsing}
                    onClick={() => void onAiFill()}
                  >
                    AI 整理
                  </Button>
                  <button
                    type="button"
                    className="dwb-linkish"
                    onClick={() => setAdvancedOpen((v) => !v)}
                  >
                    {advancedOpen ? "收起更多" : "更多选项"}
                  </button>
                  <div className="dwb-spacer" />
                  <Button
                    type="primary"
                    size="large"
                    className="dwb-send"
                    icon={<SendOutlined />}
                    loading={issuing}
                    onClick={() => void onIssue()}
                  >
                    发出
                  </Button>
                </div>

                {advancedOpen ? (
                  <div className="dwb-advanced">
                    <div>
                      <div className="dwb-label">标题</div>
                      <Input
                        value={form.title}
                        onChange={(e) => setForm((p) => ({ ...p, title: e.target.value }))}
                        placeholder="发出时的任务标题"
                      />
                    </div>
                    <div>
                      <div className="dwb-label">说明</div>
                      <Input.TextArea
                        rows={2}
                        value={form.description}
                        onChange={(e) =>
                          setForm((p) => ({ ...p, description: e.target.value }))
                        }
                        placeholder="事单里展示的办理说明"
                      />
                    </div>
                    <div className="dwb-adv-row">
                      <div>
                        <div className="dwb-label">优先级</div>
                        <Select
                          className="w-full"
                          value={form.priority}
                          onChange={(v) => setForm((p) => ({ ...p, priority: v }))}
                          options={[
                            { value: "low", label: "低" },
                            { value: "normal", label: "中" },
                            { value: "high", label: "高" }
                          ]}
                        />
                      </div>
                      <div>
                        <div className="dwb-label">时限（小时）</div>
                        <Input
                          type="number"
                          value={form.due_hours}
                          onChange={(e) =>
                            setForm((p) => ({
                              ...p,
                              due_hours: Number(e.target.value) || 4
                            }))
                          }
                        />
                      </div>
                    </div>

                    <div className="dwb-adv-wf">
                      <div className="dwb-label">智能流程（可选，一般不用）</div>
                      <p className="dwb-adv-wf-hint">
                        交办是「派人办」；智能流程在「智能处理」里跑。仅当确实要 AI 起草+人审时再关联。
                      </p>
                      {workflows.length ? (
                        <>
                          <Select
                            className="w-full"
                            allowClear
                            getPopupContainer={() => document.body}
                            value={form.workflow_id || undefined}
                            placeholder="不关联（推荐）"
                            options={workflows.map((w) => ({
                              value: w.workflow_id,
                              label: `${w.name}${w.node_count != null ? ` · ${w.node_count} 节点` : ""}`
                            }))}
                            onChange={(v) =>
                              setForm((p) => ({
                                ...p,
                                workflow_id: v || "",
                                start_workflow: false
                              }))
                            }
                          />
                          <Checkbox
                            className="dwb-wf-start"
                            checked={form.start_workflow}
                            disabled={!form.workflow_id}
                            onChange={(e) =>
                              setForm((p) => ({ ...p, start_workflow: e.target.checked }))
                            }
                          >
                            发出后同时启动该流程
                          </Checkbox>
                        </>
                      ) : (
                        <p className="dwb-wf-empty">
                          未保存流程。需要时去{" "}
                          <Link to="/workflow" className="dwb-linkish">
                            智能处理
                          </Link>{" "}
                          配置，日常交办可忽略。
                        </p>
                      )}
                    </div>
                  </div>
                ) : null}

                <p className="dwb-tip">
                  Ctrl / ⌘ + Enter 快速发出 · 小程序切「小李」可同步领取
                </p>
              </div>
            </section>
          </>
        ) : null}

        {showThread ? (
          <aside className="dwb-thread">
            {!detail ? (
              <Empty
                className="dwb-thread-empty"
                description="发出任务或点左侧事单，在这里看会话"
              />
            ) : (
              <>
                <div className="dwb-thread-head">
                  {isNarrow ? (
                    <button
                      type="button"
                      className="dwb-back"
                      onClick={() => setNarrowPane("desk")}
                    >
                      <ArrowLeftOutlined /> 返回派发
                    </button>
                  ) : null}
                  <div className="dwb-thread-title">{detail.title}</div>
                  <div className="dwb-thread-meta">
                    <span>{STATUS_LABEL[detail.status] || detail.status}</span>
                    <span>·</span>
                    <span>
                      {detail.dispatcher_label} → {detail.assignee_label}
                    </span>
                    <span>·</span>
                    <span>截止 {fmt(detail.due_at)}</span>
                  </div>
                  {detail.workflow_id ? (
                    <div className="dwb-thread-wf">
                      关联流程{" "}
                      <Link
                        to={`/workflow?workflow_id=${encodeURIComponent(detail.workflow_id)}${
                          detail.workflow_run_task_id
                            ? `&task_id=${encodeURIComponent(detail.workflow_run_task_id)}`
                            : ""
                        }`}
                      >
                        {(detail.extra?.linked_workflow_name as string) || detail.workflow_id}
                        {detail.workflow_run_task_id ? " · 查看" : ""}
                      </Link>
                    </div>
                  ) : null}
                </div>

                <div className="dwb-thread-body" ref={threadBodyRef}>
                  {timeline.length === 0 ? (
                    <div className="dwb-empty">暂无会话</div>
                  ) : (
                    timeline.map((m) => renderTimelineMsg(m))
                  )}
                </div>

                <div className="dwb-thread-foot">
                  <div className="dwb-quick">
                    {detail.status === "dispatched" &&
                    (!detail.assignee_owner_id || detail.assignee_owner_id === getOwnerId()) ? (
                      <Button
                        size="small"
                        type="primary"
                        loading={acting}
                        onClick={() =>
                          void runAction("已接收", () => claimDispatch(detail.id, actorLabel))
                        }
                      >
                        接收
                      </Button>
                    ) : null}
                    {isAssignee && ["claimed", "returned"].includes(detail.status) ? (
                      <Button
                        size="small"
                        loading={acting}
                        onClick={() =>
                          void runAction("开始办理", () =>
                            startDispatch(detail.id, note.trim(), actorLabel)
                          )
                        }
                      >
                        开始办理
                      </Button>
                    ) : null}
                    {isAssignee && detail.status === "in_progress" ? (
                      <Button
                        size="small"
                        type="primary"
                        loading={acting}
                        onClick={() => {
                          const resultNote = note.trim() || "已完成办理，请验收";
                          void runAction("已提交，等待派发人验收", () =>
                            submitDispatchForReview(detail.id, resultNote, actorLabel)
                          ).then(() => setNote(""));
                        }}
                      >
                        提交验收
                      </Button>
                    ) : null}
                    {isDispatcher && detail.status === "in_review" ? (
                      <Button
                        size="small"
                        type="primary"
                        loading={acting}
                        onClick={() =>
                          void runAction("验收通过，任务已完成", () =>
                            approveDispatch(detail.id, note.trim() || "验收通过", actorLabel)
                          )
                        }
                      >
                        验收通过
                      </Button>
                    ) : null}
                    {isDispatcher && detail.status === "in_review" ? (
                      <Button
                        size="small"
                        loading={acting}
                        onClick={() => {
                          if (!note.trim()) {
                            message.warning("请先在下方留言框填写退回原因");
                            noteRef.current?.focus();
                            return;
                          }
                          void runAction("已退回经办人修改", () =>
                            returnDispatch(detail.id, note.trim(), actorLabel)
                          ).then(() => setNote(""));
                        }}
                      >
                        退回修改
                      </Button>
                    ) : null}
                    {isDispatcher &&
                    !["done", "rejected", "cancelled"].includes(detail.status) ? (
                      <Button
                        size="small"
                        loading={acting}
                        onClick={() =>
                          void runAction("已催办", () =>
                            postDispatchMessage(detail.id, {
                              text: "请尽快推进并回传进展。",
                              actor_label: actorLabel,
                              actor_role: "boss",
                              kind: "urge"
                            })
                          )
                        }
                      >
                        催办
                      </Button>
                    ) : null}
                    <Button size="small" loading={acting} onClick={() => void onShareMeetingDemo()}>
                      分享会议号
                    </Button>
                    {isDispatcher &&
                    !["done", "rejected", "cancelled"].includes(detail.status) ? (
                      <Button
                        size="small"
                        loading={acting}
                        onClick={openReassign}
                      >
                        改派
                      </Button>
                    ) : null}
                    {isDispatcher &&
                    !["done", "rejected", "cancelled"].includes(detail.status) ? (
                      <Button
                        size="small"
                        danger
                        loading={acting}
                        onClick={() =>
                          Modal.confirm({
                            title: "确认取消这项任务？",
                            content: "取消后经办人将不能继续办理。",
                            okText: "确认取消",
                            cancelText: "返回",
                            okButtonProps: { danger: true },
                            onOk: () =>
                              runAction("任务已取消", () =>
                                cancelDispatch(detail.id, note.trim() || "派发人取消任务", actorLabel)
                              )
                          })
                        }
                      >
                        取消任务
                      </Button>
                    ) : null}
                  </div>
                  <div className="dwb-composer">
                    <Input
                      ref={noteRef}
                      placeholder="围绕这件事留言…"
                      value={note}
                      onChange={(e) => setNote(e.target.value)}
                      onPressEnter={() => void onSendNote()}
                    />
                    <Button
                      type="primary"
                      icon={<SendOutlined />}
                      loading={acting}
                      onClick={() => void onSendNote()}
                    >
                      发送
                    </Button>
                  </div>
                </div>
              </>
            )}
          </aside>
        ) : null}
      </div>
      <Modal
        title="改派任务"
        open={reassignOpen}
        confirmLoading={acting}
        okText="确认改派"
        cancelText="取消"
        onOk={() => void confirmReassign()}
        onCancel={() => setReassignOpen(false)}
      >
        <Space orientation="vertical" size={14} style={{ width: "100%" }}>
          <div>
            <div style={{ marginBottom: 6 }}>新经办人</div>
            <Select
              style={{ width: "100%" }}
              value={reassignTarget || undefined}
              placeholder="请选择经办人"
              options={targets.map((target) => ({
                value: target.owner_id,
                label: `${target.label}${target.title ? ` · ${target.title}` : ""}`
              }))}
              onChange={setReassignTarget}
            />
          </div>
          <div>
            <div style={{ marginBottom: 6 }}>重新设置办理时限</div>
            <Select
              style={{ width: "100%" }}
              value={reassignHours}
              options={[
                { value: 1, label: "1 小时" },
                { value: 2, label: "2 小时" },
                { value: 4, label: "4 小时" },
                { value: 8, label: "8 小时" },
                { value: 24, label: "1 天" }
              ]}
              onChange={setReassignHours}
            />
          </div>
        </Space>
      </Modal>
    </div>
  );
}
