/**
 * 轻量 SWR 本地缓存（wx.storage）
 */
const PREFIX = "aioffice.cache.";
const INDEX_KEY = "aioffice.cache.index";

function readIndex() {
  try {
    const raw = wx.getStorageSync(INDEX_KEY);
    return Array.isArray(raw) ? raw.map(String) : [];
  } catch (_) {
    return [];
  }
}

function writeIndex(keys) {
  try {
    wx.setStorageSync(INDEX_KEY, keys.slice(0, 40));
  } catch (_) {
    /* ignore */
  }
}

function touchIndex(key) {
  const keys = readIndex().filter((k) => k !== key);
  keys.unshift(key);
  writeIndex(keys);
}

function storageKey(key) {
  return PREFIX + String(key || "");
}

/**
 * @returns {{ data: any, at: number, ttl: number, age: number, stale: boolean } | null}
 */
function get(key) {
  try {
    const raw = wx.getStorageSync(storageKey(key));
    if (!raw || typeof raw !== "object" || !("data" in raw)) return null;
    const at = Number(raw.at) || 0;
    const ttl = Number(raw.ttl) || 0;
    const age = Date.now() - at;
    const stale = ttl > 0 && age > ttl;
    return { data: raw.data, at, ttl, age, stale };
  } catch (_) {
    return null;
  }
}

function set(key, data, ttlMs = 45000) {
  const k = String(key || "");
  if (!k) return;
  try {
    wx.setStorageSync(storageKey(k), {
      data,
      at: Date.now(),
      ttl: Math.max(0, Number(ttlMs) || 0)
    });
    touchIndex(k);
  } catch (_) {
    /* ignore */
  }
}

function remove(key) {
  try {
    wx.removeStorageSync(storageKey(key));
    writeIndex(readIndex().filter((k) => k !== key));
  } catch (_) {
    /* ignore */
  }
}

function clearAll() {
  const keys = readIndex();
  keys.forEach((k) => {
    try {
      wx.removeStorageSync(storageKey(k));
    } catch (_) {
      /* ignore */
    }
  });
  writeIndex([]);
}

function stats() {
  const keys = readIndex();
  let fresh = 0;
  let stale = 0;
  keys.forEach((k) => {
    const hit = get(k);
    if (!hit) return;
    if (hit.stale) stale += 1;
    else fresh += 1;
  });
  return { keys: keys.length, fresh, stale };
}

module.exports = {
  get,
  set,
  remove,
  clearAll,
  stats
};
