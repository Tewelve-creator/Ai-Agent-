/**
 * wx / getApp / getCurrentPages 测试桩
 * - storage 用 Map 模拟，字段与真实 app.js setSession 持久化结构一致
 * - wx.request 由各用例自行 mockImplementation，同步回调即可驱动 Promise 链
 */

const SESSION_KEY = "aioffice.session";

function createWxMock() {
  const storage = new Map();
  return {
    _storage: storage,
    getStorageSync: jest.fn((k) => (storage.has(k) ? storage.get(k) : "")),
    setStorageSync: jest.fn((k, v) => {
      storage.set(k, v);
    }),
    removeStorageSync: jest.fn((k) => {
      storage.delete(k);
    }),
    reLaunch: jest.fn(),
    switchTab: jest.fn(),
    redirectTo: jest.fn(),
    navigateTo: jest.fn(),
    showToast: jest.fn(),
    showModal: jest.fn(),
    showLoading: jest.fn(),
    hideLoading: jest.fn(),
    getSystemInfoSync: jest.fn(() => ({ platform: "devtools" })),
    request: jest.fn()
  };
}

function createAppMock(wx) {
  const globalData = {
    apiBase: "http://127.0.0.1:8000/api/v1",
    ownerId: "",
    ticket: "",
    phone: "",
    authMode: "",
    userLabel: "",
    role: "employee",
    roleLabel: "",
    title: "",
    accountKey: "",
    backendRole: ""
  };
  return {
    globalData,
    // 与真实 app.js setSession 行为一致：合并 globalData 并持久化
    setSession: jest.fn((partial) => {
      Object.assign(globalData, partial);
      wx.setStorageSync(SESSION_KEY, {
        ownerId: globalData.ownerId,
        ticket: globalData.ticket,
        userLabel: globalData.userLabel,
        role: globalData.role,
        title: globalData.title,
        accountKey: globalData.accountKey,
        phone: globalData.phone,
        roleLabel: globalData.roleLabel,
        backendRole: globalData.backendRole,
        authMode: globalData.authMode
      });
    })
  };
}

/** 在 globalData 与 storage 同时写入会话（等价真实 app.setSession） */
function seedSession(wx, app, sess) {
  Object.assign(app.globalData, sess);
  wx.setStorageSync(SESSION_KEY, { ...app.globalData });
}

/** 当前页面栈桩（登录守卫用于记录回跳目标） */
function mockCurrentPages(pages) {
  global.getCurrentPages = jest.fn(() => pages);
}

/** wx.request 按调用顺序依次返回预设响应 {url?, success|fail} */
function enqueueResponses(wx, responses) {
  const queue = [...responses];
  wx.request.mockImplementation((opts) => {
    const r = queue.shift() || { statusCode: 500, data: {} };
    setTimeout(() => {
      if (r.fail) opts.fail && opts.fail(r.fail);
      else opts.success && opts.success(r);
    }, 0);
  });
}

module.exports = {
  SESSION_KEY,
  createWxMock,
  createAppMock,
  seedSession,
  mockCurrentPages,
  enqueueResponses
};
