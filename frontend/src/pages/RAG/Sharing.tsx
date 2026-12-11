import { useState } from "react";
import { App, Button, Input, Modal, Select, Space, List } from "antd";
import { api } from "../../services/api";
export default function Sharing({ kbId }: { kbId?: string }) {
  const { message } = App.useApp();
  const [open, setOpen] = useState(false);
  const [members, setMembers] = useState<{member_id: string; access: string}[]>([]);
  const [member, setMember] = useState("");
  const [access, setAccess] = useState("read");
  const [busy, setBusy] = useState(false);
  const load = async () => setMembers((await api.get(`/rag/knowledge-bases/${kbId}/members`)).data.data.items);
  const perform = async (action: () => Promise<unknown>) => {
    setBusy(true);
    try { await action(); await load(); }
    catch (error: any) { message.error(error.response?.data?.detail || "共享操作失败"); }
    finally { setBusy(false); }
  };
  return <><Button disabled={!kbId} onClick={() => void perform(async () => { await load(); setOpen(true); })}>共享</Button>
    <Modal title="知识库共享成员" open={open} onCancel={() => setOpen(false)} footer={null}>
      <p>填写成员用户 ID。只读成员可查询和查看原文；编辑成员还可上传、重建和删除文档。</p>
      <Space wrap><Input placeholder="用户 ID" value={member} onChange={e => setMember(e.target.value)} />
        <Select value={access} onChange={setAccess} options={[{value:"read",label:"只读"},{value:"edit",label:"可编辑"}]} />
        <Button loading={busy} disabled={!member.trim()} onClick={() => void perform(() => api.post(`/rag/knowledge-bases/${kbId}/members`, {member_id:member.trim(),access}))}>保存授权</Button></Space>
      <List dataSource={members} renderItem={m => <List.Item actions={[<Button loading={busy} onClick={() => void perform(() => api.delete(`/rag/knowledge-bases/${kbId}/members/${encodeURIComponent(m.member_id)}`))}>撤销</Button>]}>{m.member_id} · {m.access === "edit" ? "可编辑" : "只读"}</List.Item>} />
    </Modal></>;
}
