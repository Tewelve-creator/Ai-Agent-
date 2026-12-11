import { useCallback, useEffect, useState } from "react";
import { Link, useNavigate, useSearchParams } from "react-router-dom";
import { message } from "antd";
import {
  approveDispatch,
  claimDispatch,
  createDispatch,
  listDispatches,
  reassignDispatch,
  startDispatch,
  submitDispatchForReview,
  type DispatchItem
} from "../../services/dispatch";
import { useAuthStore } from "../../stores/auth";
import "./mobile-dispatch.css";

type Box = "inbox" | "dispatched" | "active";
type Role = "boss" | "staff";
type Trace = { at: string; path: string; ok: boolean; detail: string };

const STATUS: Record<string, string> = {
  dispatched: "已派发",
  claimed: "已领取",
  in_progress: "办理中",
  in_review: "待验收",
  returned: "已退回",
  done: "已完成",
  rejected: "已驳回",
  cancelled: "已取消",
  expired: "已超时"
};

const BOX_LABEL: Record<Box, string> = {
  inbox: "待领取",
  active: "处理中",
  dispatched: "我派发的"
};

const ROLE_LABEL: Record<Role, string> = {
  boss: "上级视角",
  staff: "下属视角"
};

function stamp() {
  return new Date().toLocaleTimeString("zh-CN", { hour12: false });
}

type PanelAction = {
  key: string;
  label: string;
  icon: "dispatch" | "inbox" | "active" | "sent" | "review" | "observe" | "mail" | "refresh";
  onClick: () => void;
};

function PanelIcon({ name }: { name: PanelAction["icon"] }) {
  const common = {
    width: 28,
    height: 28,
    viewBox: "0 0 28 28",
    fill: "none",
    stroke: "currentColor",
    strokeWidth: 1.7,
    strokeLinecap: "round" as const,
    strokeLinejoin: "round" as const
  };
  switch (name) {
    case "dispatch":
      return (
        <svg {...common}>
          <path d="M5 14h12" />
          <path d="M14 8l6 6-6 6" />
          <path d="M5 8v12" />
        </svg>
      );
    case "inbox":
      return (
        <svg {...common}>
          <path d="M5 10h18v12H5z" />
          <path d="M5 14h5l2 3h4l2-3h5" />
        </svg>
      );
    case "active":
      return (
        <svg {...common}>
          <circle cx="14" cy="14" r="8" />
          <path d="M14 10v4l3 2" />
        </svg>
      );
    case "sent":
      return (
        <svg {...common}>
          <path d="M6 20l16-6L6 8l3 6-3 6z" />
        </svg>
      );
    case "review":
      return (
        <svg {...common}>
          <path d="M7 15l4 4 10-11" />
        </svg>
      );
    case "observe":
      return (
        <svg {...common}>
          <circle cx="14" cy="14" r="3" />
          <path d="M4 14c3-6 7-8 10-8s7 2 10 8c-3 6-7 8-10 8s-7-2-10-8z" />
        </svg>
      );
    case "mail":
      return (
        <svg {...common}>
          <rect x="5" y="8" width="18" height="13" rx="2" />
          <path d="M5 10l9 7 9-7" />
        </svg>
      );
    default:
      return (
        <svg {...common}>
          <path d="M14 7v9" />
          <path d="M10 12l4 4 4-4" />
          <path d="M8 20h12" />
        </svg>
      );
  }
}

export default function MobileDispatchPage() {
  const navigate = useNavigate();
  const [searchParams, setSearchParams] = useSearchParams();
  const demoShell = searchParams.get("demo") === "1";
  const initialRole: Role = searchParams.get("role") === "boss" ? "boss" : "staff";
  const user = useAuthStore((s) => s.user);
  const email = user?.email || "";
  const [role, setRole] = useState<Role>(initialRole);
  const [box, setBox] = useState<Box>(initialRole === "boss" ? "dispatched" : "inbox");
  const [items, setItems] = useState<DispatchItem[]>([]);
  const [loading, setLoading] = useState(false);
  const [acting, setActing] = useState(false);
  const [view, setView] = useState<"feed" | "create" | "detail">("feed");
  const [active, setActive] = useState<DispatchItem | null>(null);
  const [traces, setTraces] = useState<Trace[]>([]);
  const [plusOpen, setPlusOpen] = useState(false);
  const [composer, setComposer] = useState("");
  const [staffFilter, setStaffFilter] = useState("");

  const [title, setTitle] = useState("请审核并回复：客户询价");
  const [assignee, setAssignee] = useState("销售专员");
  const [desc, setDesc] = useState("工作流将暂停于人工审核；请领取后办理并通过/驳回。");
  const [dueHours, setDueHours] = useState(4);
  const [priority, setPriority] = useState("high");
  const [emailId, setEmailId] = useState("");
  const [workflowId, setWorkflowId] = useState("");

  const pushTrace = useCallback((path: string, ok: boolean, detail: string) => {
    setTraces((prev) => [{ at: stamp(), path, ok, detail }, ...prev].slice(0, 16));
  }, []);

  const switchRole = (next: Role) => {
    setRole(next);
    setPlusOpen(false);
    setView("feed");
    setActive(null);
    setComposer("");
    setStaffFilter("");
    setBox(next === "boss" ? "dispatched" : "inbox");
    const sp = new URLSearchParams(searchParams);
    sp.set("role", next);
    setSearchParams(sp, { replace: true });
  };

  const refresh = useCallback(async (boxOverride?: Box) => {
    const target = boxOverride ?? box;
    setLoading(true);
    try {
      const res = await listDispatches(target);
      setItems(res.data?.items || []);
      pushTrace(`GET /dispatch?box=${target}`, true, `${res.data?.total ?? 0} tasks`);
    } catch (err: unknown) {
      const detail =
        (err as { response?: { data?: { detail?: string } } })?.response?.data?.detail ||
        (err instanceof Error ? err.message : "加载失败");
      pushTrace(`GET /dispatch?box=${target}`, false, String(detail));
      message.error(String(detail));
    } finally {
      setLoading(false);
    }
  }, [box, pushTrace]);

  useEffect(() => {
    void refresh();
  }, [refresh]);

  const switchBox = (next: Box) => {
    setBox(next);
    setView("feed");
    setActive(null);
    setPlusOpen(false);
  };

  const onCreate = async (quickTitle?: string) => {
    const finalTitle = (quickTitle ?? title).trim();
    if (!finalTitle) {
      message.warning("请填写任务标题");
      return;
    }
    setActing(true);
    try {
      const res = await createDispatch({
        title: finalTitle,
        description: quickTitle ? `一句话派发：${finalTitle}` : desc,
        assignee_label: assignee || "一线专员",
        priority,
        due_hours: dueHours,
        email_id: emailId ? Number(emailId) : undefined,
        workflow_id: workflowId || undefined,
        dispatcher_label: email || "主管",
        mailbox: email
      });
      pushTrace(
        "POST /dispatch/",
        true,
        `id=${res.data.id} · notify_email=#${res.data.notify_email_id}`
      );
      message.success("已派发。可切换到「下属视角」领取办理");
      setComposer("");
      setPlusOpen(false);
      setView("feed");
      setBox("dispatched");
      const listed = await listDispatches("dispatched");
      setItems(listed.data?.items || []);
    } catch (err: unknown) {
      const detail =
        (err as { response?: { data?: { detail?: string } } })?.response?.data?.detail ||
        (err instanceof Error ? err.message : "派发失败");
      pushTrace("POST /dispatch/", false, String(detail));
      message.error(String(detail));
    } finally {
      setActing(false);
    }
  };

  const runAction = async (
    label: string,
    path: string,
    fn: () => Promise<{ data: DispatchItem }>,
    opts?: { nextBox?: Box }
  ) => {
    setActing(true);
    try {
      const res = await fn();
      setActive(res.data);
      pushTrace(path, true, `status=${res.data.status}`);
      message.success(label);
      if (opts?.nextBox) {
        setBox(opts.nextBox);
        await refresh(opts.nextBox);
      } else {
        await refresh();
      }
    } catch (err: unknown) {
      const detail =
        (err as { response?: { data?: { detail?: string } } })?.response?.data?.detail ||
        (err instanceof Error ? err.message : "操作失败");
      pushTrace(path, false, String(detail));
      message.error(String(detail));
    } finally {
      setActing(false);
    }
  };

  const bossPanel: PanelAction[] = [
    {
      key: "create",
      label: "派发任务",
      icon: "dispatch",
      onClick: () => {
        setPlusOpen(false);
        setView("create");
      }
    },
    {
      key: "mine",
      label: "我派发的",
      icon: "sent",
      onClick: () => switchBox("dispatched")
    },
    {
      key: "observe",
      label: "观测进度",
      icon: "observe",
      onClick: () => navigate("/m/observe")
    },
    {
      key: "mail",
      label: "站内信",
      icon: "mail",
      onClick: () => navigate("/email?folder=inbox")
    },
    {
      key: "to-staff",
      label: "下属视角",
      icon: "inbox",
      onClick: () => switchRole("staff")
    },
    {
      key: "refresh",
      label: "刷新",
      icon: "refresh",
      onClick: () => {
        setPlusOpen(false);
        void refresh();
      }
    }
  ];

  const staffPanel: PanelAction[] = [
    {
      key: "inbox",
      label: "待领取",
      icon: "inbox",
      onClick: () => switchBox("inbox")
    },
    {
      key: "active",
      label: "处理中",
      icon: "active",
      onClick: () => switchBox("active")
    },
    {
      key: "review",
      label: "去审核",
      icon: "review",
      onClick: () => navigate("/m/review")
    },
    {
      key: "mail",
      label: "站内信",
      icon: "mail",
      onClick: () => navigate("/email?folder=inbox")
    },
    {
      key: "observe",
      label: "看进度",
      icon: "observe",
      onClick: () => navigate("/m/observe")
    },
    {
      key: "to-boss",
      label: "上级视角",
      icon: "dispatch",
      onClick: () => switchRole("boss")
    },
    {
      key: "refresh",
      label: "刷新",
      icon: "refresh",
      onClick: () => {
        setPlusOpen(false);
        void refresh();
      }
    }
  ];

  const panelActions = role === "boss" ? bossPanel : staffPanel;

  const filteredItems =
    role === "staff" && staffFilter.trim()
      ? items.filter((it) => {
          const q = staffFilter.trim().toLowerCase();
          return (
            it.title.toLowerCase().includes(q) ||
            (it.dispatcher_label || "").toLowerCase().includes(q) ||
            (STATUS[it.status] || it.status).includes(staffFilter.trim())
          );
        })
      : items;

  const headerTitle =
    view === "create"
      ? "派发任务"
      : view === "detail"
        ? "任务详情"
        : `${ROLE_LABEL[role]} · ${BOX_LABEL[box]}`;

  return (
    <div className={`mdsp-stage${demoShell ? " demo" : ""}`}>
      <aside className="mdsp-rail">
        <div className="mdsp-eyebrow">Task Bus · Dual Role</div>
        <h1>上下级任务总线</h1>
        <p className="mdsp-lead">
          顶部切换 <b>上级 / 下属</b>。下属视角主演示：待领取 → 领取 → 办理 → 审核。
          状态机 <code>dispatched → claimed → in_review → done</code>。
        </p>
        <ul className="mdsp-bullets">
          <li>?role=staff 下属（默认）</li>
          <li>?role=boss 上级派发</li>
          <li>同账号可演示全流程</li>
        </ul>
        <div className="mdsp-links">
          <Link to="/m/dispatch?role=staff">下属视角 →</Link>
          <Link to="/m/dispatch?role=boss">上级视角 →</Link>
          <Link to="/m/review">人审决策端 →</Link>
        </div>
      </aside>

      <div className="mdsp-phone">
        <div className={`mdsp-phone-inner role-${role}`}>
          <div className="mdsp-notch" />
          <header className="mdsp-top">
            <button
              type="button"
              className="mdsp-back"
              onClick={() => {
                if (view !== "feed") {
                  setView("feed");
                  setActive(null);
                  setPlusOpen(false);
                }
              }}
            >
              {view === "feed" ? "任务" : "‹"}
            </button>
            <div className="mdsp-top-center">
              <div className="mdsp-title">{headerTitle}</div>
              <div className="mdsp-sub">{email || "当前账号"}</div>
            </div>
            <button
              type="button"
              className="mdsp-chip"
              disabled={loading}
              onClick={() => void refresh()}
            >
              {loading ? "…" : "刷新"}
            </button>
          </header>

          {view === "feed" && (
            <div className="mdsp-role-bar" role="tablist" aria-label="视角切换">
              <button
                type="button"
                role="tab"
                aria-selected={role === "staff"}
                className={role === "staff" ? "on" : ""}
                onClick={() => switchRole("staff")}
              >
                下属视角
              </button>
              <button
                type="button"
                role="tab"
                aria-selected={role === "boss"}
                className={role === "boss" ? "on" : ""}
                onClick={() => switchRole("boss")}
              >
                上级视角
              </button>
            </div>
          )}

          {view === "feed" && (
            <div className="mdsp-feed">
              <div className="mdsp-sys">
                {role === "staff"
                  ? `下属工作台 · ${BOX_LABEL[box]} · 点气泡领取/办理`
                  : `上级工作台 · ${BOX_LABEL[box]} · 下方一句话派发`}
              </div>
              {filteredItems.length === 0 ? (
                <div className="mdsp-empty">
                  {role === "staff" ? (
                    <>
                      暂无待办。
                      <button type="button" className="mdsp-text-link" onClick={() => switchRole("boss")}>
                        切到上级视角派一条
                      </button>
                      ，再回来领取。
                    </>
                  ) : (
                    <>
                      暂无派发。在下方输入一句话发送，或点 <b>+</b> →「派发任务」。
                    </>
                  )}
                </div>
              ) : (
                filteredItems.map((it) => {
                  const asBoss = role === "boss";
                  return (
                    <button
                      key={it.id}
                      type="button"
                      className={`mdsp-bubble ${asBoss ? "out" : "in"}`}
                      onClick={() => {
                        setActive(it);
                        setView("detail");
                        setPlusOpen(false);
                      }}
                    >
                      <div className="mdsp-bubble-meta">
                        <span className={`mdsp-pill ${it.status}`}>{STATUS[it.status] || it.status}</span>
                        {it.overdue && <span className="mdsp-warn">超时</span>}
                        {role === "staff" && it.status === "dispatched" && (
                          <span className="mdsp-hint">点开领取</span>
                        )}
                      </div>
                      <div className="mdsp-bubble-title">{it.title}</div>
                      <div className="mdsp-bubble-sub">
                        {asBoss
                          ? `→ ${it.assignee_label}`
                          : `来自 ${it.dispatcher_label || "上级"}`}{" "}
                        · {it.priority}
                      </div>
                    </button>
                  );
                })
              )}
            </div>
          )}

          {view === "create" && (
            <div className="mdsp-body">
              {role !== "boss" ? (
                <div className="mdsp-empty">
                  派发仅在上级视角可用。
                  <button type="button" className="mdsp-text-link" onClick={() => switchRole("boss")}>
                    切换上级视角
                  </button>
                </div>
              ) : (
                <>
                  <label className="mdsp-label">任务标题</label>
                  <input className="mdsp-input" value={title} onChange={(e) => setTitle(e.target.value)} />
                  <label className="mdsp-label">接收人（业务标签）</label>
                  <input className="mdsp-input" value={assignee} onChange={(e) => setAssignee(e.target.value)} />
                  <label className="mdsp-label">说明</label>
                  <textarea className="mdsp-area" value={desc} onChange={(e) => setDesc(e.target.value)} />
                  <div className="mdsp-grid2">
                    <div>
                      <label className="mdsp-label">截止(小时)</label>
                      <input
                        className="mdsp-input"
                        type="number"
                        min={0.5}
                        step={0.5}
                        value={dueHours}
                        onChange={(e) => setDueHours(Number(e.target.value) || 4)}
                      />
                    </div>
                    <div>
                      <label className="mdsp-label">优先级</label>
                      <select
                        className="mdsp-input"
                        value={priority}
                        onChange={(e) => setPriority(e.target.value)}
                      >
                        <option value="low">low</option>
                        <option value="normal">normal</option>
                        <option value="high">high</option>
                      </select>
                    </div>
                  </div>
                  <label className="mdsp-label">绑定 email_id（可选）</label>
                  <input
                    className="mdsp-input"
                    placeholder="客户邮件 ID"
                    value={emailId}
                    onChange={(e) => setEmailId(e.target.value)}
                  />
                  <label className="mdsp-label">绑定 workflow_id（可选）</label>
                  <input
                    className="mdsp-input"
                    placeholder="工作流 ID"
                    value={workflowId}
                    onChange={(e) => setWorkflowId(e.target.value)}
                  />
                  <button
                    type="button"
                    className="mdsp-btn primary"
                    disabled={acting}
                    onClick={() => void onCreate()}
                  >
                    派发到任务总线
                  </button>
                </>
              )}
            </div>
          )}

          {view === "detail" && active && (
            <div className="mdsp-body">
              <div className={`mdsp-hero ${role === "staff" ? "staff" : ""}`}>
                <div className="mdsp-hero-kicker">
                  {role === "staff" ? "下属办理" : "上级跟踪"} · TaskDispatch
                </div>
                <div className="mdsp-hero-title">{active.title}</div>
                <div className="mdsp-hero-meta">
                  {STATUS[active.status]} · {active.assignee_label}
                  {active.overdue ? " · OVERDUE" : ""}
                </div>
              </div>
              <div className="mdsp-tech">
                <div>来自 = {active.dispatcher_label}</div>
                <div>接收 = {active.assignee_label}</div>
                <div>status = {active.status}</div>
                <div>due_at = {active.due_at || "-"}</div>
              </div>
              <p className="mdsp-desc">{active.description || "无说明"}</p>

              <div className="mdsp-actions">
                {role === "staff" && active.status === "dispatched" && (
                  <button
                    type="button"
                    className="mdsp-btn primary"
                    disabled={acting}
                    onClick={() =>
                      void runAction(
                        "已领取",
                        `POST /dispatch/${active.id}/claim`,
                        () => claimDispatch(active.id),
                        { nextBox: "active" }
                      )
                    }
                  >
                    领取任务
                  </button>
                )}
                {role === "staff" && active.status === "claimed" && (
                  <button
                    type="button"
                    className="mdsp-btn primary"
                    disabled={acting}
                    onClick={() =>
                      void runAction("进入办理", `POST /dispatch/${active.id}/start`, () =>
                        startDispatch(active.id, "经办人开始办理")
                      )
                    }
                  >
                    开始办理
                  </button>
                )}
                {role === "staff" && active.status === "in_progress" && (
                    <button
                      type="button"
                      className="mdsp-btn primary"
                      disabled={acting}
                      onClick={() =>
                        void runAction("已提交验收", `POST /dispatch/${active.id}/submit-review`, () =>
                          submitDispatchForReview(active.id, "经办人已提交办理结果")
                        )
                      }
                    >
                      提交验收
                    </button>
                  )}
                {role === "boss" && active.status === "in_review" && (
                  <button
                    type="button"
                    className="mdsp-btn primary"
                    disabled={acting}
                    onClick={() =>
                      void runAction("验收通过", `POST /dispatch/${active.id}/approve`, () =>
                        approveDispatch(active.id, "上级验收通过")
                      )
                    }
                  >
                    验收通过
                  </button>
                )}
                {role === "staff" && active.status === "in_review" && (
                  <Link className="mdsp-btn ghost" to="/m/review">
                    去人审闸门办理 →
                  </Link>
                )}
                {role === "boss" &&
                  (active.status === "dispatched" ||
                    active.status === "claimed" ||
                    active.status === "expired" ||
                    active.overdue) && (
                    <button
                      type="button"
                      className="mdsp-btn ghost"
                      disabled={acting}
                      onClick={() =>
                        void runAction("已改派", `POST /dispatch/${active.id}/reassign`, () =>
                          reassignDispatch(active.id, {
                            assignee_label: "替补专员",
                            extend_hours: 2
                          })
                        )
                      }
                    >
                      超时改派
                    </button>
                  )}
                {role === "boss" && (
                  <button
                    type="button"
                    className="mdsp-btn primary"
                    onClick={() => switchRole("staff")}
                  >
                    切到下属视角办理 →
                  </button>
                )}
                {active.notify_email_id != null && (
                  <Link
                    className="mdsp-btn ghost"
                    to={`/email?folder=inbox&id=${active.notify_email_id}`}
                  >
                    打开站内任务信
                  </Link>
                )}
              </div>
            </div>
          )}

          {view === "feed" && (
            <div className={`mdsp-dock ${plusOpen ? "open" : ""}`}>
              {plusOpen && (
                <div className="mdsp-plus-panel">
                  <div className="mdsp-plus-grid">
                    {panelActions.map((a) => (
                      <button key={a.key} type="button" className="mdsp-plus-item" onClick={a.onClick}>
                        <span className="mdsp-plus-icon" aria-hidden>
                          <PanelIcon name={a.icon} />
                        </span>
                        <span className="mdsp-plus-label">{a.label}</span>
                      </button>
                    ))}
                  </div>
                  <div className="mdsp-plus-dots" aria-hidden>
                    <span className="on" />
                    <span />
                  </div>
                </div>
              )}

              <div className="mdsp-composer">
                {role === "boss" ? (
                  <>
                    <button
                      type="button"
                      className="mdsp-composer-icon"
                      title="语音派发（演示）"
                      onClick={() => message.info("演示：语音派发可后接 ASR，现用文字输入")}
                    >
                      <svg
                        width="22"
                        height="22"
                        viewBox="0 0 24 24"
                        fill="none"
                        stroke="currentColor"
                        strokeWidth="1.8"
                      >
                        <rect x="9" y="3" width="6" height="11" rx="3" />
                        <path d="M5 11a7 7 0 0014 0" />
                        <path d="M12 18v3" />
                      </svg>
                    </button>
                    <input
                      className="mdsp-composer-input"
                      value={composer}
                      placeholder="一句话派发给下属…"
                      onChange={(e) => setComposer(e.target.value)}
                      onFocus={() => setPlusOpen(false)}
                      onKeyDown={(e) => {
                        if (e.key === "Enter") {
                          e.preventDefault();
                          void onCreate(composer);
                        }
                      }}
                    />
                    {composer.trim() ? (
                      <button
                        type="button"
                        className="mdsp-send"
                        disabled={acting}
                        onClick={() => void onCreate(composer)}
                      >
                        派发
                      </button>
                    ) : (
                      <button
                        type="button"
                        className={`mdsp-plus-btn ${plusOpen ? "on" : ""}`}
                        aria-label="更多"
                        onClick={() => setPlusOpen((v) => !v)}
                      >
                        +
                      </button>
                    )}
                  </>
                ) : (
                  <>
                    <button
                      type="button"
                      className="mdsp-composer-icon"
                      title="待领取"
                      onClick={() => switchBox("inbox")}
                    >
                      <PanelIcon name="inbox" />
                    </button>
                    <input
                      className="mdsp-composer-input"
                      value={staffFilter}
                      placeholder="搜索待办 / 上级名称…"
                      onChange={(e) => setStaffFilter(e.target.value)}
                      onFocus={() => setPlusOpen(false)}
                    />
                    <button
                      type="button"
                      className={`mdsp-plus-btn ${plusOpen ? "on" : ""}`}
                      aria-label="更多"
                      onClick={() => setPlusOpen((v) => !v)}
                    >
                      +
                    </button>
                  </>
                )}
              </div>
            </div>
          )}
        </div>
      </div>

      <aside className="mdsp-rail mdsp-rail-right">
        <div className="mdsp-trace-title">Bus Trace</div>
        <div className="mdsp-trace-list">
          {traces.length === 0 ? (
            <div className="mdsp-empty">派发/领取后显示 API</div>
          ) : (
            traces.map((t, i) => (
              <div key={`${t.at}-${i}`} className={`mdsp-trace ${t.ok ? "ok" : "bad"}`}>
                <div className="mdsp-trace-head">
                  <span>{t.at}</span>
                  <span>{t.ok ? "OK" : "ERR"}</span>
                </div>
                <div className="mdsp-trace-path">{t.path}</div>
                <div className="mdsp-trace-detail">{t.detail}</div>
              </div>
            ))
          )}
        </div>
      </aside>
    </div>
  );
}
