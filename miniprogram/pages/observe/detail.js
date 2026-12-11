const auth = require("../../utils/auth");
const workflow = require("../../utils/workflow");

const STATUS = {
  waiting_human: "待审核",
  running: "进行中",
  success: "已完成",
  failed: "失败",
  idle: "未开始",
  queued: "排队中"
};

/** 技术 id / 类型 → 中文节点名 */
const NODE_CN = {
  n_start: "开始",
  n_end: "结束",
  n_email: "邮件识别",
  n_human: "人工审核",
  n_rag: "知识检索",
  n_ai: "AI 生成",
  n_send: "自动发送",
  n_archive: "归档",
  start: "开始",
  end: "结束",
  email_recognize: "邮件识别",
  human_review: "人工审核",
  rag: "知识检索",
  knowledge_rag: "知识检索",
  ai_generate: "AI 生成",
  auto_send: "自动发送",
  archive: "归档",
  llm: "AI 处理"
};

function looksTechnical(text) {
  const s = String(text || "");
  if (!s) return true;
  if (/^n[_-]/i.test(s)) return true;
  if (/^[a-z][a-z0-9_]*$/i.test(s) && !/[\u4e00-\u9fff]/.test(s)) return true;
  return false;
}

function nodeLabelCn(item) {
  const raw = item.label || item.node_id || "";
  if (raw && !looksTechnical(raw) && /[\u4e00-\u9fff]/.test(raw)) return raw;
  const id = String(item.node_id || "").toLowerCase();
  const type = String(item.node_type || "").toLowerCase();
  if (NODE_CN[id]) return NODE_CN[id];
  if (NODE_CN[type]) return NODE_CN[type];
  for (const [k, v] of Object.entries(NODE_CN)) {
    if (id.includes(k) || type.includes(k)) return v;
  }
  if (raw && !looksTechnical(raw)) return raw;
  return "处理节点";
}

Page({
  data: {
    taskId: "",
    snap: null,
    statusLabel: "",
    currentLabel: "",
    pipeline: []
  },

  onLoad(query) {
    this.setData({ taskId: query.task_id || "" });
  },

  async onShow() {
    try {
      const s = await auth.requireLogin();
      if (!s) return;
      const res = await workflow.fetchObserveSnapshot(this.data.taskId);
      const snap = res.data;
      const pipeline = (snap.pipeline || []).map((item) => ({
        ...item,
        labelCn: nodeLabelCn(item),
        statusLabel: STATUS[item.status] || item.status || "未知",
        stepLabel: `第${item.superstep}步`
      }));
      const cur = snap.current_node;
      this.setData({
        snap,
        statusLabel: STATUS[snap.status] || snap.status,
        currentLabel: cur ? nodeLabelCn(cur) : snap.paused_node_id || "-",
        pipeline
      });
    } catch (e) {
      wx.showToast({ title: e.message || "加载失败", icon: "none" });
    }
  },

  goReview() {
    wx.switchTab({ url: "/pages/review/index" });
  },

  onUrge() {
    wx.showModal({
      title: "催办（演示）",
      content:
        "正式环境可接企微机器人 / 站内信。当前演示：请经办人打开「待审」或「任务」继续办理。",
      showCancel: false
    });
  }
});
