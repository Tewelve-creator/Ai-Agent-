/**
 * 工作流移动决策 API
 * - 待审：GET /workflow/pending-reviews + POST /workflow/{id}/resume
 * - 观测：GET /workflow/observe/runs + GET /workflow/observe/{task_id}
 */
const { request } = require("./request");

function listPendingReviews(limit = 20) {
  return request({ url: `/workflow/pending-reviews?limit=${limit}` });
}

function fetchPending(taskId) {
  return request({ url: `/workflow/pending/${encodeURIComponent(taskId)}` });
}

function resumeReview(workflowId, body) {
  return request({
    url: `/workflow/${encodeURIComponent(workflowId)}/resume`,
    method: "POST",
    data: body
  });
}

function listObserveRuns(limit = 20, status) {
  const q = status
    ? `?limit=${limit}&status=${encodeURIComponent(status)}`
    : `?limit=${limit}`;
  return request({ url: `/workflow/observe/runs${q}` });
}

function fetchObserveSnapshot(taskId) {
  return request({ url: `/workflow/observe/${encodeURIComponent(taskId)}` });
}

/** 待审草稿改写：style = concise|formal|followup */
function aiRewriteDraft(body) {
  return request({
    url: "/workflow/ai-rewrite",
    method: "POST",
    data: body,
    timeout: 20000,
    noRetry: true
  });
}

module.exports = {
  listPendingReviews,
  fetchPending,
  resumeReview,
  listObserveRuns,
  fetchObserveSnapshot,
  aiRewriteDraft
};
