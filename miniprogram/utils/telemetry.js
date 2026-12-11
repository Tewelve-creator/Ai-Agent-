/**
 * 请求耗时环形缓冲 —— 供诊断页与答辩演示
 */
const MAX = 40;
const buf = [];

function record(entry) {
  const row = {
    at: Date.now(),
    url: String((entry && entry.url) || "").slice(0, 120),
    method: String((entry && entry.method) || "GET").toUpperCase(),
    status: entry && entry.status != null ? entry.status : 0,
    ms: Math.max(0, Number((entry && entry.ms) || 0)),
    requestId: String((entry && entry.requestId) || ""),
    retried: !!(entry && entry.retried),
    ok: !!(entry && entry.ok),
    error: entry && entry.error ? String(entry.error).slice(0, 80) : ""
  };
  buf.push(row);
  while (buf.length > MAX) buf.shift();
  return row;
}

function percentile(sorted, p) {
  if (!sorted.length) return 0;
  const idx = Math.min(sorted.length - 1, Math.max(0, Math.ceil((p / 100) * sorted.length) - 1));
  return sorted[idx];
}

function getSnapshot() {
  const recent = buf.slice().reverse();
  const msList = buf.map((r) => r.ms).filter((n) => n > 0);
  const sorted = msList.slice().sort((a, b) => a - b);
  const sum = msList.reduce((a, b) => a + b, 0);
  const errors = buf.filter((r) => !r.ok).length;
  return {
    total: buf.length,
    errors,
    avgMs: msList.length ? Math.round(sum / msList.length) : 0,
    p95Ms: percentile(sorted, 95),
    recent
  };
}

function clear() {
  buf.length = 0;
}

/** 测试用：重置缓冲 */
function _resetForTest() {
  clear();
}

module.exports = {
  record,
  getSnapshot,
  clear,
  _resetForTest
};
