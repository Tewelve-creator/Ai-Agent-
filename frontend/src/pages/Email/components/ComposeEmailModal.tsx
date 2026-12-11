import { useEffect, useState } from "react";
import { Input, Modal } from "antd";
import type { EmailDetail } from "../../../types/email";
import { useAuthStore } from "../../../stores/auth";
import {
  type ComposeMode,
  buildComposeDraft,
  formatAccountSender
} from "../composeUtils";

type Props = {
  open: boolean;
  mode: ComposeMode;
  detail?: EmailDetail;
  sending: boolean;
  onCancel: () => void;
  onSend: (payload: { to: string; subject: string; body: string; asDraft: boolean }) => void;
};

export default function ComposeEmailModal({ open, mode, detail, sending, onCancel, onSend }: Props) {
  const user = useAuthStore((s) => s.user);
  const accountEmail = user?.email?.trim() || user?.phone?.trim() || "";
  const accountSender = formatAccountSender(accountEmail, user?.name);
  const [to, setTo] = useState("");
  const [subject, setSubject] = useState("");
  const [body, setBody] = useState("");

  useEffect(() => {
    if (!open) {
      setTo("");
      setSubject("");
      setBody("");
      return;
    }
    if (!detail) return;
    const draft = buildComposeDraft(detail, mode, accountEmail);
    setTo(draft.to);
    setSubject(draft.subject);
    // 回复 / 全部回复 / 转发：正文一律默认空白
    setBody("");
  }, [open, mode, detail, accountEmail]);

  const title = !detail
    ? "写邮件"
    : mode === "forward"
      ? "转发邮件"
      : mode === "replyAll"
        ? "全部回复"
        : "回复邮件";

  return (
    <Modal
      title={title}
      open={open}
      onCancel={onCancel}
      okText="发送"
      cancelText="取消"
      confirmLoading={sending}
      onOk={() => onSend({ to, subject, body, asDraft: false })}
      footer={(_, { OkBtn, CancelBtn }) => (
        <div className="flex justify-end gap-2">
          <CancelBtn />
          <button
            type="button"
            className="h-8 px-3 rounded-lg border border-[#e5eaf2] text-slate-600 text-[13px] hover:border-[#c9dbff] hover:text-[#246BFE]"
            disabled={sending}
            onClick={() => onSend({ to, subject, body, asDraft: true })}
          >
            存草稿
          </button>
          <OkBtn />
        </div>
      )}
      width={720}
      destroyOnHidden
    >
      <div className="space-y-3 pt-1">
        <div>
          <div className="text-[12px] text-slate-500 mb-1">发件人</div>
          <Input value={accountSender} disabled />
        </div>
        <div>
          <div className="text-[12px] text-slate-500 mb-1">收件人</div>
          <Input
            value={to}
            onChange={(e) => setTo(e.target.value)}
            placeholder="多个地址用分号分隔，例如 lina@company.com; pm-team@company.com"
          />
        </div>
        <div>
          <div className="text-[12px] text-slate-500 mb-1">主题</div>
          <Input value={subject} onChange={(e) => setSubject(e.target.value)} />
        </div>
        <div>
          <div className="text-[12px] text-slate-500 mb-1">正文</div>
          <Input.TextArea
            value={body}
            onChange={(e) => setBody(e.target.value)}
            placeholder={
              mode === "forward"
                ? "填写转发说明（可选），收件人必填后发送"
                : "在此输入回复内容"
            }
            autoSize={{ minRows: 10, maxRows: 18 }}
          />
        </div>
      </div>
    </Modal>
  );
}
