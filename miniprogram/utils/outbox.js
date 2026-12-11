/**
 * 交办消息离线发件箱：失败入队，网络恢复后 flush
 */
const STORAGE_KEY = "aioffice.outbox";
const MAX_ITEMS = 30;
const MAX_RETRIES = 5;

let flushing = false;

function readQueue() {
  try {
    const raw = wx.getStorageSync(STORAGE_KEY);
    return Array.isArray(raw) ? raw : [];
  } catch (_) {
    return [];
  }
}

function writeQueue(list) {
  try {
    wx.setStorageSync(STORAGE_KEY, list.slice(0, MAX_ITEMS));
  } catch (_) {
    /* ignore */
  }
}

function size() {
  return readQueue().length;
}

function list() {
  return readQueue();
}

/**
 * @param {{ issueId: string, payload: object, clientMsgId?: string }} item
 */
function enqueue(item) {
  const clientMsgId =
    (item && item.clientMsgId) ||
    `c_${Date.now().toString(36)}_${Math.random().toString(36).slice(2, 8)}`;
  const row = {
    issueId: String((item && item.issueId) || ""),
    payload: (item && item.payload) || {},
    clientMsgId,
    createdAt: Date.now(),
    retries: 0
  };
  if (!row.issueId) return null;
  const q = readQueue().filter((x) => x.clientMsgId !== clientMsgId);
  q.push(row);
  writeQueue(q);
  return row;
}

function removeByClientMsgId(clientMsgId) {
  writeQueue(readQueue().filter((x) => x.clientMsgId !== clientMsgId));
}

/**
 * 逐条发送；sendFn(issueId, payload) 返回 Promise
 * @returns {Promise<{ sent: number, failed: number, remaining: number }>}
 */
async function flush(sendFn) {
  if (flushing) return { sent: 0, failed: 0, remaining: size() };
  flushing = true;
  let sent = 0;
  let failed = 0;
  try {
    const q = readQueue();
    const remain = [];
    for (const row of q) {
      try {
        await sendFn(row.issueId, {
          ...row.payload,
          client_msg_id: row.clientMsgId
        });
        sent += 1;
      } catch (_) {
        failed += 1;
        const retries = (row.retries || 0) + 1;
        if (retries < MAX_RETRIES) {
          remain.push({ ...row, retries });
        }
      }
    }
    writeQueue(remain);
    return { sent, failed, remaining: remain.length };
  } finally {
    flushing = false;
  }
}

function clear() {
  writeQueue([]);
}

module.exports = {
  enqueue,
  flush,
  size,
  list,
  removeByClientMsgId,
  clear
};
