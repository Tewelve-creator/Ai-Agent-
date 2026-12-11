import { Button, Modal, Typography } from "antd";
import { ThunderboltOutlined } from "@ant-design/icons";

const { Text, Paragraph } = Typography;

export type SmartProcessPrompt = {
  emailId: number;
  subject: string;
  sender?: string;
};

type Props = {
  open: boolean;
  prompt: SmartProcessPrompt | null;
  loading?: boolean;
  onCancel: () => void;
  /** 仅查看：关闭弹窗，不跑工作流 */
  onViewOnly: () => void;
  /** 读取并智能处理 */
  onConfirm: () => void;
};

/** 新邮件导入 / 选中后：询问是否触发智能邮件工作流 */
export default function SmartProcessConfirmModal({
  open,
  prompt,
  loading,
  onCancel,
  onViewOnly,
  onConfirm
}: Props) {
  return (
    <Modal
      open={open}
      title={
        <span className="inline-flex items-center gap-2">
          <ThunderboltOutlined className="text-[#246BFE]" />
          收到新邮件 · 是否智能处理？
        </span>
      }
      onCancel={loading ? undefined : onCancel}
      destroyOnHidden
      footer={[
        <Button key="view" disabled={loading} onClick={onViewOnly}>
          仅查看
        </Button>,
        <Button key="ok" type="primary" loading={loading} onClick={onConfirm}>
          读取并智能处理
        </Button>
      ]}
    >
      <Paragraph className="!mb-2 text-slate-600">
        系统已收到邮件，确认后将按「智能邮件处理」工作流执行：识别 → 知识库检索 → AI 起草 →
        人工审核。无需手动填写邮件 ID。
      </Paragraph>
      {prompt && (
        <div className="rounded-xl border border-[#e8edf5] bg-[#f8fafc] px-4 py-3">
          <Text type="secondary" className="text-xs">
            邮件 #{prompt.emailId}
          </Text>
          <div className="mt-1 font-medium text-slate-800 line-clamp-2">{prompt.subject || "(无主题)"}</div>
          {prompt.sender ? (
            <div className="mt-1 text-xs text-slate-500">发件人：{prompt.sender}</div>
          ) : null}
        </div>
      )}
    </Modal>
  );
}
