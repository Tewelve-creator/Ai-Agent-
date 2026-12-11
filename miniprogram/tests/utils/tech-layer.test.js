const { createWxMock } = require("../helpers/wx-mock");

describe("telemetry", () => {
  let telemetry;

  beforeEach(() => {
    jest.resetModules();
    telemetry = require("../../utils/telemetry");
    telemetry._resetForTest();
  });

  test("record 环形缓冲与 snapshot 统计", () => {
    telemetry.record({
      url: "/a",
      method: "GET",
      status: 200,
      ms: 40,
      requestId: "r1",
      ok: true
    });
    telemetry.record({
      url: "/b",
      method: "POST",
      status: 500,
      ms: 100,
      requestId: "r2",
      ok: false,
      error: "fail"
    });
    const snap = telemetry.getSnapshot();
    expect(snap.total).toBe(2);
    expect(snap.errors).toBe(1);
    expect(snap.avgMs).toBe(70);
    expect(snap.recent[0].requestId).toBe("r2");
  });

  test("超过容量时丢弃最旧", () => {
    for (let i = 0; i < 45; i += 1) {
      telemetry.record({
        url: `/u${i}`,
        method: "GET",
        status: 200,
        ms: i,
        requestId: `id${i}`,
        ok: true
      });
    }
    const snap = telemetry.getSnapshot();
    expect(snap.total).toBe(40);
    expect(snap.recent[0].requestId).toBe("id44");
  });
});

describe("cache", () => {
  let cache;
  let wx;

  beforeEach(() => {
    jest.resetModules();
    wx = createWxMock();
    global.wx = wx;
    cache = require("../../utils/cache");
    cache.clearAll();
  });

  test("set/get 新鲜命中", () => {
    cache.set("home:staff:1", { kpis: [1] }, 60000);
    const hit = cache.get("home:staff:1");
    expect(hit).not.toBeNull();
    expect(hit.data.kpis).toEqual([1]);
    expect(hit.stale).toBe(false);
    expect(cache.stats().fresh).toBe(1);
  });

  test("过期标记 stale", () => {
    cache.set("k", { a: 1 }, 1);
    const old = Date.now;
    Date.now = () => old() + 50;
    try {
      const hit = cache.get("k");
      expect(hit.stale).toBe(true);
      expect(cache.stats().stale).toBe(1);
    } finally {
      Date.now = old;
    }
  });
});

describe("outbox", () => {
  let outbox;
  let wx;

  beforeEach(() => {
    jest.resetModules();
    wx = createWxMock();
    global.wx = wx;
    outbox = require("../../utils/outbox");
    outbox.clear();
  });

  test("enqueue 增加队列", () => {
    const row = outbox.enqueue({
      issueId: "iss-1",
      payload: { text: "hi" },
      clientMsgId: "c1"
    });
    expect(row.clientMsgId).toBe("c1");
    expect(outbox.size()).toBe(1);
  });

  test("flush 成功后清空", async () => {
    outbox.enqueue({ issueId: "iss-1", payload: { text: "a" }, clientMsgId: "c1" });
    outbox.enqueue({ issueId: "iss-1", payload: { text: "b" }, clientMsgId: "c2" });
    const sendFn = jest.fn().mockResolvedValue({});
    const r = await outbox.flush(sendFn);
    expect(r.sent).toBe(2);
    expect(r.remaining).toBe(0);
    expect(outbox.size()).toBe(0);
    expect(sendFn).toHaveBeenCalledTimes(2);
  });

  test("flush 失败保留并增加 retries", async () => {
    outbox.enqueue({ issueId: "iss-1", payload: { text: "a" }, clientMsgId: "c1" });
    const sendFn = jest.fn().mockRejectedValue(new Error("offline"));
    const r = await outbox.flush(sendFn);
    expect(r.failed).toBe(1);
    expect(r.remaining).toBe(1);
    expect(outbox.list()[0].retries).toBe(1);
  });
});
