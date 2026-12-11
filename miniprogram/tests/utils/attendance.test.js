/**
 * utils/attendance.js：上传超时 / 401 手机号会话清退
 */
const {
  createWxMock,
  createAppMock,
  seedSession
} = require("../helpers/wx-mock");

let wx;
let app;
let attendance;
let guard;

beforeEach(() => {
  jest.resetModules();
  wx = createWxMock();
  app = createAppMock(wx);
  global.wx = wx;
  global.getApp = () => app;
  global.getCurrentPages = () => [{ route: "pages/attendance/punch", options: {} }];

  // prepareFaceImage / fs stubs so uploadForm can run with base64 shortcut
  wx.getFileSystemManager = jest.fn(() => ({
    readFile: ({ success }) => success && success({ data: "fake" }),
    unlink: ({ success }) => success && success({}),
    access: ({ success }) => success && success({})
  }));
  wx.arrayBufferToBase64 = jest.fn(() => "YmFzZTY0");
  wx.uploadFile = jest.fn();
  wx.getNetworkType = jest.fn((opts) => opts.success && opts.success({ networkType: "wifi" }));
  wx.getSystemInfo = jest.fn((opts) => opts.success && opts.success({ platform: "devtools", brand: "devtools", model: "tool" }));

  guard = require("../../utils/login_guard");
  attendance = require("../../utils/attendance");
});

describe("attendance uploadForm", () => {
  test("wx.request 带 timeout", async () => {
    seedSession(wx, app, {
      ownerId: "o1",
      ticket: "t1",
      phone: "13800000000",
      authMode: "phone"
    });
    wx.request.mockImplementation((opts) => {
      expect(opts.timeout).toBe(30000);
      setTimeout(
        () => opts.success({ statusCode: 200, data: { code: 0, ok: true } }),
        0
      );
    });
    const res = await attendance.punch({
      type: "in",
      lat: 38.8,
      lng: 115.4,
      base64: "YmFzZTY0"
    });
    expect(res.ok || res.code === 0 || res).toBeTruthy();
    expect(wx.request).toHaveBeenCalled();
  });

  test("phone 模式续期失败 → clearSession + redirectToLogin", async () => {
    seedSession(wx, app, {
      ownerId: "o1",
      ticket: "t1",
      phone: "13800000000",
      authMode: "phone"
    });
    // 第一次上传 401；renewTicket 也会走 request，一并失败
    wx.request.mockImplementation((opts) => {
      setTimeout(() => opts.success({ statusCode: 401, data: { detail: "expired" } }), 0);
    });
    await expect(
      attendance.punch({
        type: "in",
        lat: 38.8,
        lng: 115.4,
        base64: "YmFzZTY0"
      })
    ).rejects.toBeTruthy();
    expect(app.globalData.ticket === "" || !app.globalData.ticket).toBe(true);
    expect(wx.reLaunch).toHaveBeenCalled();
  });

  test("allowCampusDemoLocation 仅 devtools", () => {
    expect(attendance.allowCampusDemoLocation({ platform: "devtools" })).toBe(true);
    expect(attendance.allowCampusDemoLocation({ platform: "ios" })).toBe(false);
    expect(attendance.allowCampusDemoLocation({ platform: "android" })).toBe(false);
    expect(attendance.allowCampusDemoLocation(null)).toBe(false);
  });
});
