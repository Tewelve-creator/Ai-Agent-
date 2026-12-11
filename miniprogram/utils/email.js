/**
 * 邮件轻量只读（移动端看草稿，不改邮件模块后端）
 */
const { request } = require("./request");

function listEmails({ folder = "drafts", page = 1, pageSize = 20 } = {}) {
  return request({
    url: `/email?folder=${encodeURIComponent(folder)}&page=${page}&page_size=${pageSize}&source=all`
  });
}

function getEmail(id) {
  return request({ url: `/email/${encodeURIComponent(id)}` });
}

module.exports = {
  listEmails,
  getEmail
};
