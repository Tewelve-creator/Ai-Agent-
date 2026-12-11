/**
 * 待审提醒：轮询 pending-reviews + 提醒收件箱，更新「待审」角标；
 * 有新待审时轻提示（非微信系统推送）。
 */
const { request } = require("./request");

let polling = false;
let timer = null;
/** 首次轮询只建基线，避免打开就弹一堆历史待审 */
let primed = false;
const SEEN_KEY = "aioffice.review.seen_task_ids";

function listPushInbox(unreadOnly = true) {
  return request({
    url: `/workflow/demo/push-inbox?unread_only=${unreadOnly ? "true" : "false"}`
  });
}

function ackPush(pushId) {
  return request({
    url: `/workflow/demo/push-inbox/${encodeURIComponent(pushId)}/ack`,
    method: "POST"
  });
}

function simulatePush(body = {}) {
  return request({
    url: "/workflow/demo/simulate-mobile-push",
    method: "POST",
    data: body
  });
}

function updateReviewBadge(count) {
  try {
    if (count > 0) {
      wx.setTabBarBadge({ index: 1, text: count > 99 ? "99+" : String(count) });
    } else {
      wx.removeTabBarBadge({ index: 1 });
    }
  } catch (_) {
    /* tab 未就绪时忽略 */
  }
}

function loadSeenIds() {
  try {
    const raw = wx.getStorageSync(SEEN_KEY);
    return Array.isArray(raw) ? raw.map(String) : [];
  } catch (_) {
    return [];
  }
}

function saveSeenIds(ids) {
  try {
    wx.setStorageSync(SEEN_KEY, ids.slice(0, 50));
  } catch (_) {
    /* ignore */
  }
}

function notifyNewReviews(count, sampleTitle) {
  const title =
    count === 1
      ? `待审：${String(sampleTitle || "请尽快处理").slice(0, 18)}`
      : `有 ${count} 条新待审，请处理`;
  try {
    wx.vibrateShort({ type: "medium" });
  } catch (_) {
    /* ignore */
  }
  wx.showToast({ title, icon: "none", duration: 2800 });
}

async function ackUnreadPushes() {
  try {
    const pushRes = await listPushInbox(true);
    const items = (pushRes.data && pushRes.data.items) || [];
    await Promise.all(
      items.map((it) => (it && it.id ? ackPush(it.id).catch(() => null) : Promise.resolve()))
    );
    return items;
  } catch (_) {
    return [];
  }
}

async function pollOnce() {
  if (polling) return;
  polling = true;
  try {
    const app = getApp();
    if (!app.globalData.ownerId || !app.globalData.ticket) return;

    const [pendingRes, unreadPushes] = await Promise.all([
      request({ url: "/workflow/pending-reviews?limit=20" }).catch(() => null),
      listPushInbox(true).catch(() => null)
    ]);

    const pendingItems = (pendingRes && pendingRes.data && pendingRes.data.items) || [];
    const pendingCount =
      (pendingRes && pendingRes.data && pendingRes.data.total) || pendingItems.length || 0;
    updateReviewBadge(pendingCount);

    const taskIds = pendingItems.map((it) => String(it.task_id || "")).filter(Boolean);
    const pushItems = (unreadPushes && unreadPushes.data && unreadPushes.data.items) || [];
    for (const p of pushItems) {
      const tid = String((p && p.task_id) || "");
      if (tid && !taskIds.includes(tid)) taskIds.push(tid);
    }

    const seen = loadSeenIds();
    const fresh = taskIds.filter((id) => !seen.includes(id));

    if (primed && fresh.length > 0) {
      const sample =
        (pushItems.find((p) => fresh.includes(String(p.task_id))) || {}).body ||
        (pendingItems.find((it) => fresh.includes(String(it.task_id))) || {}).email_subject ||
        (pendingItems.find((it) => fresh.includes(String(it.task_id))) || {}).name ||
        "";
      notifyNewReviews(fresh.length, sample);
    }

    primed = true;
    saveSeenIds(Array.from(new Set([...seen, ...taskIds])));

    // 已反映到角标/列表后确认收件箱，避免未读堆积
    if (pushItems.length > 0) {
      await ackUnreadPushes();
    }
  } catch (_) {
    /* 后端未开时安静失败 */
  } finally {
    polling = false;
  }
}

function startPushPoll(intervalMs = 5000) {
  stopPushPoll();
  pollOnce();
  timer = setInterval(pollOnce, intervalMs);
}

function stopPushPoll() {
  if (timer) {
    clearInterval(timer);
    timer = null;
  }
}

module.exports = {
  listPushInbox,
  ackPush,
  simulatePush,
  pollOnce,
  startPushPoll,
  stopPushPoll,
  updateReviewBadge
};
