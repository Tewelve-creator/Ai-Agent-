import { api } from "./api";

export type MeetingInvite = {
  id: string;
  batch_id?: string;
  target_owner_id?: string;
  from_owner_id?: string;
  from_label?: string;
  title?: string;
  text?: string;
  meeting_code?: string;
  join_url?: string;
  room_name?: string;
  at?: string;
  unread?: boolean;
  kind?: string;
};

export async function broadcastMeetingInvite(body: {
  title?: string;
  text?: string;
  meeting_code?: string;
  join_url?: string;
  room_name?: string;
  from_label?: string;
  scope?: string;
  target_owner_ids?: string[];
}) {
  const res = await api.post("/meeting-invites/broadcast", body);
  return res.data as {
    code: number;
    message: string;
    data: {
      batch_id: string;
      meeting_code: string;
      join_url: string;
      title: string;
      target_count: number;
      targets: string[];
    };
  };
}

export async function listMeetingInvites(unreadOnly = true) {
  const res = await api.get("/meeting-invites/", {
    params: { unread_only: unreadOnly }
  });
  return res.data as {
    code: number;
    message: string;
    data: { items: MeetingInvite[]; total: number };
  };
}

export async function ackMeetingInvite(id: string) {
  const res = await api.post(`/meeting-invites/${encodeURIComponent(id)}/ack`);
  return res.data as { code: number; message: string; data: { acked: boolean } };
}
