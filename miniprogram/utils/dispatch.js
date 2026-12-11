/**
 * 任务中心 API（对接 backend /api/v1/dispatch）
 * 产品名：工作交办 / 我的待办 · 负责人：徐宏卓
 */
const { request } = require("./request");

function listDispatches(box = "inbox") {
  return request({ url: `/dispatch/?box=${encodeURIComponent(box)}&limit=40` });
}

function getDispatch(id) {
  return request({ url: `/dispatch/${encodeURIComponent(id)}` });
}

function createDispatch(body) {
  return request({ url: "/dispatch/", method: "POST", data: body });
}

function claimDispatch(id, actorLabel = "") {
  return request({
    url: `/dispatch/${encodeURIComponent(id)}/claim`,
    method: "POST",
    data: { actor_label: actorLabel }
  });
}

function startReviewDispatch(id, note = "", actorLabel = "") {
  return request({
    url: `/dispatch/${encodeURIComponent(id)}/start-review`,
    method: "POST",
    data: { note, actor_label: actorLabel }
  });
}

function completeDispatch(id, note = "", actorLabel = "") {
  return request({
    url: `/dispatch/${encodeURIComponent(id)}/complete`,
    method: "POST",
    data: { note, actor_label: actorLabel }
  });
}

function postMessage(id, body) {
  return request({
    url: `/dispatch/${encodeURIComponent(id)}/message`,
    method: "POST",
    data: body
  });
}

/** 一句话交办 → 结构化字段 */
function aiParseDispatch(utterance) {
  return request({
    url: "/dispatch/ai-parse",
    method: "POST",
    data: { utterance },
    timeout: 20000,
    noRetry: true
  });
}

/** 下属事单 AI：note|leave|support */
function aiAssistDispatch(body) {
  return request({
    url: "/dispatch/ai-assist",
    method: "POST",
    data: body,
    timeout: 20000,
    noRetry: true
  });
}

/** 答辩演示数据：交办多状态 + 客户邮件 */
function seedDefenseDemo(body) {
  return request({
    url: "/dispatch/demo/seed-defense",
    method: "POST",
    data: body
  });
}

/** 通告任务：上级一点 → 演示下属任务中心可见 */
function broadcastAnnounce(body = {}) {
  return request({
    url: "/dispatch/broadcast-announce",
    method: "POST",
    data: body
  });
}

function listIssueTargets() {
  return request({ url: "/dispatch/targets" });
}

/** 上级下发：类型 + 单独/全体 */
function issueDispatch(body) {
  return request({
    url: "/dispatch/issue",
    method: "POST",
    data: body
  });
}

module.exports = {
  listDispatches,
  getDispatch,
  createDispatch,
  claimDispatch,
  startReviewDispatch,
  completeDispatch,
  postMessage,
  aiParseDispatch,
  aiAssistDispatch,
  seedDefenseDemo,
  broadcastAnnounce,
  listIssueTargets,
  issueDispatch
};
