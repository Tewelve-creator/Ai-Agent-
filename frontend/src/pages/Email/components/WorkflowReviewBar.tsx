import { useEffect, useState } from "react";
import { Button, Input, Space, Alert } from "antd";
import { CheckOutlined, CloseOutlined } from "@ant-design/icons";
import type { WorkflowReviewStatus } from "../workflowReviewMeta";

type Props = {
  loading?: boolean;
  status?: WorkflowReviewStatus;
  onApprove: (draft: string) => void;
  onReject: (draft: string, comment: string) => void;
  initialDraft: string;
};

/** 邮件详情内嵌：工作流待审通过/驳回；通过后展示「已通过」 */
export default function WorkflowReviewBar({
  loading,
  status = "pending",
  onApprove,
  onReject,
  initialDraft
}: Props) {
  const [draft, setDraft] = useState(initialDraft);
  const [comment, setComment] = useState("");
  const [rejectMode, setRejectMode] = useState(false);

  useEffect(() => {
    setDraft(initialDraft);
  }, [initialDraft]);

  if (status === "approved") {
    return (
      <div className="mx-5 mb-3 rounded-xl border border-emerald-200 bg-emerald-50/80 px-4 py-3">
        <Alert
          type="success"
          showIcon
          className="!mb-3 !bg-transparent !border-0 !p-0"
          message="工作流审核已通过"
          description="该草稿已通过审核，流程已继续执行。下方为当时确认的回复正文。"
        />
        <div className="text-xs text-slate-500 mb-1">回复正文</div>
        <div className="rounded-lg border border-emerald-100 bg-white px-3 py-2 text-[13.5px] leading-6 text-slate-700 whitespace-pre-wrap">
          {draft || "（无正文）"}
        </div>
      </div>
    );
  }

  if (status === "rejected") {
    return (
      <div className="mx-5 mb-3 rounded-xl border border-rose-200 bg-rose-50/80 px-4 py-3">
        <Alert
          type="error"
          showIcon
          className="!mb-3 !bg-transparent !border-0 !p-0"
          message="工作流审核已驳回"
          description="该草稿已驳回，流程已按驳回分支继续。下方为当时的回复正文。"
        />
        <div className="text-xs text-slate-500 mb-1">回复正文</div>
        <div className="rounded-lg border border-rose-100 bg-white px-3 py-2 text-[13.5px] leading-6 text-slate-700 whitespace-pre-wrap">
          {draft || "（无正文）"}
        </div>
      </div>
    );
  }

  return (
    <div className="mx-5 mb-3 rounded-xl border border-amber-200 bg-amber-50/80 px-4 py-3">
      <Alert
        type="warning"
        showIcon
        className="!mb-3 !bg-transparent !border-0 !p-0"
        message="工作流待人工审核"
        description="下方为 AI 生成的回复草稿，可直接修改。确认后在本页点击通过或驳回，无需再跳转工作流页。"
      />
      <div className="text-xs text-slate-500 mb-1">回复草稿（可编辑）</div>
      <Input.TextArea
        value={draft}
        onChange={(e) => setDraft(e.target.value)}
        rows={8}
        className="!mb-3"
        disabled={loading}
      />
      {rejectMode ? (
        <div className="mb-3">
          <div className="text-xs text-slate-500 mb-1">驳回原因（建议填写）</div>
          <Input.TextArea
            value={comment}
            onChange={(e) => setComment(e.target.value)}
            rows={2}
            placeholder="例如：语气不当 / 事实有误 / 需补充材料…"
            disabled={loading}
          />
        </div>
      ) : null}
      <Space wrap>
        <Button
          type="primary"
          icon={<CheckOutlined />}
          loading={loading}
          onClick={() => onApprove(draft)}
        >
          通过并继续
        </Button>
        {!rejectMode ? (
          <Button danger icon={<CloseOutlined />} disabled={loading} onClick={() => setRejectMode(true)}>
            驳回
          </Button>
        ) : (
          <>
            <Button
              danger
              type="primary"
              icon={<CloseOutlined />}
              loading={loading}
              onClick={() => onReject(draft, comment)}
            >
              确认驳回
            </Button>
            <Button disabled={loading} onClick={() => setRejectMode(false)}>
              取消
            </Button>
          </>
        )}
      </Space>
    </div>
  );
}
