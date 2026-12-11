/**
 * UI 遮挡清理：showLoading(mask) / Toast 残留会挡住页内点击，
 * 但 tabBar 仍可切换——表现为「底栏正常、按钮全无反应」。
 */

function safeHideLoading() {
  try {
    wx.hideLoading();
  } catch (_) {
    /* ignore */
  }
}

function safeHideToast() {
  try {
    wx.hideToast();
  } catch (_) {
    /* ignore */
  }
}

/** 进入页面 / 点击前调用：清掉可能残留的全屏遮罩 */
function clearUiBlockers() {
  safeHideLoading();
  safeHideToast();
  // 个别基础库需连点两次 hideLoading 才卸掉 mask
  setTimeout(() => {
    safeHideLoading();
  }, 0);
}

function safeShowLoading(title, mask) {
  try {
    // 默认禁止 mask：遮罩是「点击无反应」的主要来源
    wx.showLoading({
      title: title || "加载中",
      mask: false
    });
  } catch (_) {
    /* ignore */
  }
}

module.exports = {
  safeHideLoading,
  safeHideToast,
  clearUiBlockers,
  safeShowLoading
};
