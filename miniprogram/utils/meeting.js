/**
 * 会议邀请广播（不绑交办）
 */
const { request } = require("./request");

function broadcastMeeting(body = {}) {
  return request({
    url: "/meeting-invites/broadcast",
    method: "POST",
    data: body
  });
}

function listMeetingInvites(unreadOnly = true) {
  return request({
    url: `/meeting-invites/?unread_only=${unreadOnly ? "true" : "false"}`
  });
}

function ackMeetingInvite(id) {
  return request({
    url: `/meeting-invites/${encodeURIComponent(id)}/ack`,
    method: "POST"
  });
}

module.exports = {
  broadcastMeeting,
  listMeetingInvites,
  ackMeetingInvite
};
