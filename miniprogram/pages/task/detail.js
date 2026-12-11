/**
 * 交办详情 · 办理台（状态 / 时限 / 快捷话术 / 会话）
 */
const auth = require("../../utils/auth");
const dispatchApi = require("../../utils/dispatch");
const workflow = require("../../utils/workflow");
const outbox = require("../../utils/outbox");

const STATUS = {
  dispatched: "待接收",
  claimed: "已接收",
  in_review: "办理中",
  done: "已完成",
  rejected: "已驳回",
  expired: "已超时"
};

const PRIORITY = {
  low: "低优先",
  normal: "普通",
  high: "高优先"
};

const STEPS = [
  { key: "dispatched", label: "待领" },
  { key: "claimed", label: "已领" },
  { key: "in_review", label: "办理" },
  { key: "done", label: "完成" }
];

const QUICK_STAFF = [
  { key: "progress", text: "已跟进，稍后回传结果。" },
  { key: "support", text: "办理中遇到阻塞，需要上级支援。" },
  { key: "done_soon", text: "材料已齐，预计今日办结。" },
  { key: "need_info", text: "请补充背景信息后再推进。" }
];

const QUICK_BOSS = [
  { key: "urge", text: "请尽快推进并回传进展。" },
  { key: "prio", text: "本事项提高优先级，今日务必有结果。" },
  { key: "ok", text: "收到，按此方案继续。" }
];

function formatDue(iso) {
  if (!iso) return { dueText: "未设时限", remainText: "", overdue: false, urgent: false };
  const t = Date.parse(iso);
  if (Number.isNaN(t)) return { dueText: "", remainText: "", overdue: false, urgent: false };
  const d = new Date(t);
  const pad = (n) => String(n).padStart(2, "0");
  const dueText = `${pad(d.getMonth() + 1)}-${pad(d.getDate())} ${pad(d.getHours())}:${pad(d.getMinutes())}`;
  const diff = t - Date.now();
  if (diff < 0) {
    const h = Math.max(1, Math.ceil(-diff / 3600000));
    return {
      dueText,
      remainText: h >= 24 ? `已超时 ${Math.floor(h / 24)} 天` : `已超时 ${h} 小时`,
      overdue: true,
      urgent: true
    };
  }
  const h = Math.ceil(diff / 3600000);
  return {
    dueText,
    remainText: h < 1 ? "不到 1 小时" : h < 24 ? `剩余 ${h} 小时` : `剩余 ${Math.ceil(h / 24)} 天`,
    overdue: false,
    urgent: h <= 4
  };
}

function buildSteps(status) {
  const order = ["dispatched", "claimed", "in_review", "done"];
  let idx = order.indexOf(status);
  if (status === "expired" || status === "rejected") idx = -1;
  return STEPS.map((s, i) => {
    let state = "todo";
    if (idx < 0) state = "todo";
    else if (i < idx) state = "done";
    else if (i === idx) state = "current";
    if (status === "done" && s.key === "done") state = "done";
    return { ...s, state };
  });
}

Page({
  data: {
    id: "",
    item: null,
    role: "staff",
    userLabel: "",
    statusLabel: "",
    priorityLabel: "",
    timeline: [],
    draft: "",
    acting: false,
    sending: false,
    scrollInto: "",
    hasWorkflow: false,
    workflowId: "",
    workflowTaskId: "",
    workflowName: "",
    workflowReady: false,
    dueText: "",
    remainText: "",
    overdue: false,
    urgent: false,
    steps: [],
    brief: "",
    quickPhrases: QUICK_STAFF,
    aiAssisting: false,
    aiHint: ""
  },

  onLoad(query) {
    this.setData({ id: query.id || "" });
  },

  async onShow() {
    try {
      const s = await auth.requireLogin();
      if (!s) return;
      const role = s.role === "boss" ? "boss" : "staff";
      this.setData({
        role,
        userLabel: s.userLabel || "",
        quickPhrases: role === "boss" ? QUICK_BOSS : QUICK_STAFF
      });
      await this.loadDetail();
      if (outbox.size()) {
        const r = await outbox.flush((issueId, payload) =>
          dispatchApi.postMessage(issueId, payload)
        );
        if (r.sent > 0) await this.loadDetail();
      }
    } catch (e) {
      wx.showToast({ title: e.message || "登录失败", icon: "none" });
    }
  },

  decorateTimeline(raw, role) {
    const list = Array.isArray(raw) ? raw : [];
    return list.map((m, i) => {
      const side = m.side || m.actor || "system";
      let align = "sys";
      if (side === "system") align = "sys";
      else if (side === "ai") align = "ai";
      else if (role === "boss") align = side === "boss" ? "mine" : "theirs";
      else align = side === "staff" ? "mine" : "theirs";
      const sendState = m.sendState || "";
      return {
        ...m,
        _key: m.id || m.clientMsgId || `t_${i}`,
        align,
        bubbleClass: align,
        avatarChar: String(m.actor_label || "·").slice(0, 1),
        sendState,
        sendHint:
          sendState === "pending"
            ? "发送中…"
            : sendState === "queued"
              ? "已入队，待网络恢复"
              : sendState === "failed"
                ? "发送失败"
                : ""
      };
    });
  },

  appendLocalBubble(text, clientMsgId, sendState) {
    const role = this.data.role;
    const side = role === "boss" ? "boss" : "staff";
    const msg = {
      id: clientMsgId,
      clientMsgId,
      text,
      side,
      actor_role: role,
      actor_label: this.data.userLabel,
      at_label: "刚刚",
      sendState
    };
    const prev = (this.data.timeline || []).map((m) => ({
      ...m,
      id: m.id || m._key,
      clientMsgId: m.clientMsgId,
      sendState: m.sendState,
      side:
        m.side ||
        (m.align === "mine"
          ? side
          : m.align === "theirs"
            ? role === "boss"
              ? "staff"
              : "boss"
            : m.align === "ai"
              ? "ai"
              : "system")
    }));
    const timeline = this.decorateTimeline([...prev, msg], role);
    const last = timeline.length ? timeline[timeline.length - 1]._key : "";
    this.setData({ timeline, scrollInto: last ? `msg-${last}` : "" });
  },

  patchLocalSendState(clientMsgId, sendState) {
    const timeline = (this.data.timeline || []).map((m) => {
      if (m._key !== clientMsgId && m.clientMsgId !== clientMsgId) return m;
      const next = { ...m, sendState };
      next.sendHint =
        sendState === "pending"
          ? "发送中…"
          : sendState === "queued"
            ? "已入队，待网络恢复"
            : sendState === "failed"
              ? "发送失败"
              : "";
      return next;
    });
    this.setData({ timeline });
  },

  applyItem(item) {
    const role = this.data.role;
    const server = this.decorateTimeline(item.timeline || [], role);
    const localPending = (this.data.timeline || []).filter(
      (m) => m.sendState === "pending" || m.sendState === "queued"
    );
    const keys = new Set(server.map((m) => m._key));
    const merged = server.concat(localPending.filter((m) => !keys.has(m._key)));
    const last = merged.length ? merged[merged.length - 1]._key : "";
    const wfId = String(item.workflow_id || "").trim();
    const taskId = String(item.workflow_run_task_id || "").trim();
    const name =
      (item.extra && item.extra.linked_workflow_name) ||
      (wfId ? "智能流程" : "");
    const due = formatDue(item.due_at);
    this.setData({
      item,
      statusLabel: STATUS[item.status] || item.status,
      priorityLabel: PRIORITY[item.priority] || item.priority || "普通",
      timeline: merged,
      scrollInto: last ? `msg-${last}` : "",
      hasWorkflow: !!(wfId || taskId),
      workflowId: wfId,
      workflowTaskId: taskId,
      workflowName: name,
      workflowReady: !!taskId,
      dueText: due.dueText,
      remainText: due.remainText,
      overdue: !!item.overdue || due.overdue,
      urgent: due.urgent,
      steps: buildSteps(item.status),
      brief: (item.description || "").trim()
    });
  },

  async loadDetail() {
    if (!this.data.id) return;
    try {
      const res = await dispatchApi.getDispatch(this.data.id);
      this.applyItem(res.data || {});
    } catch (e) {
      wx.showToast({ title: e.message || "加载失败", icon: "none" });
    }
  },

  async waitWorkflowReady(maxTries = 8) {
    for (let i = 0; i < maxTries; i += 1) {
      await this.loadDetail();
      if (this.data.workflowTaskId) return true;
      await new Promise((r) => setTimeout(r, 800));
    }
    return !!this.data.workflowTaskId;
  },

  onDraft(e) {
    this.setData({ draft: e.detail.value, aiHint: "" });
  },

  onQuickPhrase(e) {
    const text = (e.currentTarget.dataset && e.currentTarget.dataset.text) || "";
    if (!text) return;
    this.setData({ draft: text, aiHint: "" });
  },

  onAiAssist() {
    if (this.data.aiAssisting) return;
    const isBoss = this.data.role === "boss";
    const options = isBoss
      ? [
          { kind: "note", hint: "催办：请今日回传进展", label: "催办话术" },
          { kind: "note", hint: "确认方案，鼓励继续推进", label: "确认推进" },
          { kind: "support", hint: "需要下属补充卡点说明", label: "要卡点说明" }
        ]
      : [
          { kind: "note", hint: "", label: "进展说明" },
          { kind: "leave", hint: "", label: "请假说明" },
          { kind: "support", hint: "", label: "请求支援" }
        ];
    wx.showActionSheet({
      itemList: options.map((o) => o.label),
      success: (res) => {
        const opt = options[res.tapIndex];
        if (opt) void this.runAiAssist(opt.kind, opt.hint, opt.label);
      }
    });
  },

  async runAiAssist(kind, hint, label) {
    const item = this.data.item || {};
    this.setData({ aiAssisting: true, aiHint: "" });
    try {
      const res = await dispatchApi.aiAssistDispatch({
        kind: kind || "note",
        title: item.title || "",
        description: item.description || "",
        hint: hint || (this.data.draft || "").trim().slice(0, 200),
        dispatch_id: this.data.id || ""
      });
      const data = res.data || {};
      const text = String(data.text || "").trim();
      if (!text) throw new Error("未返回文案");
      const mode = data.mode === "llm" ? "AI" : "规则";
      this.setData({
        draft: text,
        aiHint: `${mode}·${label || data.summary || "已填入"}，可改后再发`
      });
      wx.showToast({ title: "已填入输入框", icon: "none" });
    } catch (e) {
      wx.showToast({ title: e.message || "生成失败", icon: "none" });
    } finally {
      this.setData({ aiAssisting: false });
    }
  },

  async onSend() {
    const text = (this.data.draft || "").trim();
    if (!text || !this.data.id) return;
    const clientMsgId = `c_${Date.now().toString(36)}_${Math.random()
      .toString(36)
      .slice(2, 8)}`;
    const payload = {
      text,
      actor_role: this.data.role,
      actor_label: this.data.userLabel,
      client_msg_id: clientMsgId
    };
    this.setData({ sending: true, draft: "" });
    this.appendLocalBubble(text, clientMsgId, "pending");
    try {
      const res = await dispatchApi.postMessage(this.data.id, payload);
      this.applyItem(res.data || {});
    } catch (e) {
      outbox.enqueue({
        issueId: this.data.id,
        payload,
        clientMsgId
      });
      this.patchLocalSendState(clientMsgId, "queued");
      wx.showToast({
        title: "已入队，网络恢复后自动发送",
        icon: "none"
      });
    } finally {
      this.setData({ sending: false });
    }
  },

  async onUrge() {
    this.setData({ acting: true });
    try {
      const res = await dispatchApi.postMessage(this.data.id, {
        text: "请尽快推进并回传进展。",
        actor_role: "boss",
        actor_label: this.data.userLabel,
        kind: "urge"
      });
      this.applyItem(res.data || {});
      wx.showToast({ title: "已催办", icon: "none" });
    } catch (e) {
      wx.showToast({ title: e.message || "催办失败", icon: "none" });
    } finally {
      this.setData({ acting: false });
    }
  },

  async onShareMeeting() {
    this.setData({ acting: true });
    try {
      const code = String(Math.floor(100000000 + Math.random() * 900000000));
      const title = (this.data.item && this.data.item.title) || "对齐会";
      const res = await dispatchApi.postMessage(this.data.id, {
        kind: "meeting",
        text: `请准时参加「${title}」视频对齐会`,
        actor_role: this.data.role,
        actor_label: this.data.userLabel,
        meeting: {
          meeting_code: code,
          join_url: `/calendar?tab=video&code=${code}`,
          room_name: `demo_${code}`,
          title: `${title} · 视频对齐`
        }
      });
      this.applyItem(res.data || {});
      wx.showToast({ title: `已分享 ${code}`, icon: "none" });
    } catch (e) {
      wx.showToast({ title: e.message || "分享失败", icon: "none" });
    } finally {
      this.setData({ acting: false });
    }
  },

  onCopyMeetingCode(e) {
    const code = (e.currentTarget.dataset && e.currentTarget.dataset.code) || "";
    if (!code) return;
    wx.setClipboardData({
      data: String(code),
      success: () => wx.showToast({ title: "已复制会议号", icon: "none" })
    });
  },

  async runAction(label, fn) {
    this.setData({ acting: true });
    try {
      const res = await fn();
      this.applyItem(res.data || {});
      wx.showToast({ title: label, icon: "success" });
      return res.data || {};
    } catch (e) {
      wx.showToast({ title: e.message || "失败", icon: "none" });
      return null;
    } finally {
      this.setData({ acting: false });
    }
  },

  async onClaim() {
    const item = await this.runAction("已接收", () =>
      dispatchApi.claimDispatch(this.data.id, this.data.userLabel)
    );
    if (!item) return;
    if (item.workflow_id || this.data.hasWorkflow) {
      const ready = (item.workflow_run_task_id || "").trim()
        ? true
        : await this.waitWorkflowReady(6);
      if (ready && this.data.workflowTaskId) {
        wx.showToast({ title: "已领取；可查看关联流程", icon: "none" });
      }
    }
  },

  onStart() {
    this.runAction("进入办理", () =>
      dispatchApi.startReviewDispatch(this.data.id, "开始办理", this.data.userLabel)
    );
  },

  onComplete() {
    this.runAction("已完成", () =>
      dispatchApi.completeDispatch(this.data.id, "已完成", this.data.userLabel)
    );
  },

  async onOpenWorkflow() {
    let taskId = this.data.workflowTaskId;
    const workflowId = this.data.workflowId;
    const name = this.data.workflowName || "智能流程";
    if (!taskId && this.data.hasWorkflow) {
      wx.showLoading({ title: "等待流程…", mask: true });
      const ready = await this.waitWorkflowReady(8);
      wx.hideLoading();
      taskId = this.data.workflowTaskId;
      if (!ready || !taskId) {
        wx.showToast({ title: "流程尚未就绪", icon: "none" });
        return;
      }
    }
    if (!taskId) {
      wx.showToast({ title: "未关联流程", icon: "none" });
      return;
    }
    this.setData({ acting: true });
    try {
      await workflow.fetchPending(taskId);
      wx.navigateTo({
        url: `/pages/review/detail?task_id=${encodeURIComponent(taskId)}&workflow_id=${encodeURIComponent(workflowId || "")}&name=${encodeURIComponent(name)}`
      });
    } catch (e) {
      wx.navigateTo({
        url: `/pages/observe/detail?task_id=${encodeURIComponent(taskId)}`
      });
    } finally {
      this.setData({ acting: false });
    }
  },

  goMine() {
    wx.switchTab({ url: "/pages/mine/index" });
  }
});
