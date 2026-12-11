import {
  ArrowLeftOutlined,
  DeleteOutlined,
  DownloadOutlined,
  EllipsisOutlined,
  EyeOutlined,
  FolderOpenOutlined,
  FormOutlined,
  LeftOutlined,
  MailOutlined,
  PaperClipOutlined,
  RetweetOutlined,
  RightOutlined,
  ShareAltOutlined,
  StarFilled,
  StarOutlined,
  ThunderboltOutlined
} from "@ant-design/icons";
import { Avatar, Button, Dropdown, Empty, Spin, Tag, Tooltip } from "antd";
import type { MenuProps } from "antd";
import type { EmailDetail, EmailListItem } from "../../../types/email";
import { getAttachmentDownloadUrl } from "../../../services/email";
import WorkflowReviewBar from "./WorkflowReviewBar";
import { stripWorkflowReviewMarker, stripMultiAgentDraftMarker, isMultiAgentDraft } from "../workflowReviewMeta";

function formatDateTime(iso: string) {
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return iso;
  const y = d.getFullYear();
  const m = String(d.getMonth() + 1).padStart(2, "0");
  const day = String(d.getDate()).padStart(2, "0");
  const hh = String(d.getHours()).padStart(2, "0");
  const mm = String(d.getMinutes()).padStart(2, "0");
  return `${y}-${m}-${day} ${hh}:${mm}`;
}

function parseSender(sender: string) {
  const m = sender.match(/^(.*?)\s*<([^>]+)>$/);
  if (m) return { name: m[1].trim(), email: m[2].trim() };
  return { name: sender, email: sender };
}

function fileExtBadge(name: string) {
  const ext = name.split(".").pop()?.toUpperCase() || "FILE";
  if (ext === "PDF") return { label: "PDF", className: "email-pdf-badge" };
  return {
    label: ext.slice(0, 4),
    className:
      "w-10 h-10 rounded-[10px] bg-[#eef4ff] text-[#246BFE] flex items-center justify-center text-[10px] font-bold"
  };
}

type Props = {
  detail?: EmailDetail;
  loading: boolean;
  list: EmailListItem[];
  onBack: () => void;
  onDelete: () => void;
  onMarkUnread: () => void;
  onToggleStar: () => void;
  onMoveArchive: () => void;
  onPrev: () => void;
  onNext: () => void;
  onReply: () => void;
  onReplyAll: () => void;
  onForward: () => void;
  onCreateTask: () => void;
  onSmartProcess?: () => void;
  smartProcessing?: boolean;
  /** 工作流待审 / 已审：在邮件页直接通过/驳回，或展示已通过/已驳回 */
  workflowReview?: {
    loading?: boolean;
    status?: "pending" | "approved" | "rejected";
    onApprove: (draft: string) => void;
    onReject: (draft: string, comment: string) => void;
  } | null;
};

export default function EmailDetailPanel({
  detail,
  loading,
  list,
  onBack,
  onDelete,
  onMarkUnread,
  onToggleStar,
  onMoveArchive,
  onPrev,
  onNext,
  onReply,
  onReplyAll,
  onForward,
  onCreateTask,
  onSmartProcess,
  smartProcessing,
  workflowReview
}: Props) {
  if (loading) {
    return (
      <section className="flex-1 min-w-0 h-full bg-white flex items-center justify-center border-r border-[#e8edf5]">
        <Spin description="加载邮件详情..." />
      </section>
    );
  }

  if (!detail) {
    return (
      <section className="flex-1 min-w-0 h-full bg-white flex items-center justify-center border-r border-[#e8edf5]">
        <Empty description="请选择一封邮件查看详情" image={Empty.PRESENTED_IMAGE_SIMPLE} />
      </section>
    );
  }

  const sender = parseSender(detail.sender);
  const idx = list.findIndex((i) => i.id === detail.id);
  const avatarText = sender.name.slice(0, 1) || "邮";

  const moreMenu: MenuProps = {
    items: [
      { key: "reply", label: "回复", icon: <FormOutlined />, onClick: onReply },
      { key: "replyAll", label: "全部回复", icon: <RetweetOutlined />, onClick: onReplyAll },
      { key: "forward", label: "转发", icon: <ShareAltOutlined />, onClick: onForward },
      { type: "divider" },
      { key: "unread", label: "标记为未读", icon: <MailOutlined />, onClick: onMarkUnread },
      {
        key: "star",
        label: detail.is_starred ? "取消星标" : "标为星标",
        icon: detail.is_starred ? <StarFilled /> : <StarOutlined />,
        onClick: onToggleStar
      },
      { key: "archive", label: "归档", icon: <FolderOpenOutlined />, onClick: onMoveArchive },
      { key: "task", label: "创建任务", icon: <FormOutlined />, onClick: onCreateTask },
      { type: "divider" },
      {
        key: "delete",
        label: "删除",
        icon: <DeleteOutlined />,
        danger: true,
        onClick: onDelete
      }
    ]
  };

  return (
    <section className="flex-1 min-w-0 h-full bg-white border-r border-[#e8edf5] flex flex-col">
      <div className="email-detail-toolbar">
        <div className="email-detail-toolbar-left">
          <Tooltip title="返回列表">
            <Button type="text" className="email-tool-icon" icon={<ArrowLeftOutlined />} onClick={onBack} />
          </Tooltip>
          <span className="email-toolbar-divider" />
          <Tooltip title="删除">
            <Button type="text" className="email-tool-icon" icon={<DeleteOutlined />} onClick={onDelete} />
          </Tooltip>
          <Tooltip title="标记为未读">
            <Button type="text" className="email-tool-icon" icon={<MailOutlined />} onClick={onMarkUnread} />
          </Tooltip>
          <Tooltip title="归档">
            <Button type="text" className="email-tool-icon" icon={<FolderOpenOutlined />} onClick={onMoveArchive} />
          </Tooltip>
          <Dropdown menu={moreMenu} trigger={["click"]} placement="bottomLeft">
            <Tooltip title="更多">
              <Button type="text" className="email-tool-icon" icon={<EllipsisOutlined />} />
            </Tooltip>
          </Dropdown>
        </div>
        <div className="email-detail-toolbar-right">
          <Tooltip title="上一封">
            <Button
              type="text"
              className="email-tool-icon"
              icon={<LeftOutlined />}
              disabled={idx <= 0}
              onClick={onPrev}
            />
          </Tooltip>
          <Tooltip title="下一封">
            <Button
              type="text"
              className="email-tool-icon"
              icon={<RightOutlined />}
              disabled={idx < 0 || idx >= list.length - 1}
              onClick={onNext}
            />
          </Tooltip>
        </div>
      </div>

      <div className="flex-1 overflow-y-auto px-7 py-5">
        <div className="flex items-start gap-3 mb-5">
          <Tooltip title={detail.subject} placement="bottomLeft">
            <h2 className="email-detail-subject flex-1 min-w-0 m-0">{detail.subject}</h2>
          </Tooltip>
          {detail.is_external && (
            <Tag
              className="!mt-1 !m-0 !rounded-full !border-0 !bg-[#fff7ed] !text-[#ea580c] !px-2.5 shrink-0"
            >
              外部邮件
            </Tag>
          )}
          <button
            type="button"
            className="text-lg mt-1 leading-none shrink-0"
            onClick={onToggleStar}
          >
            {detail.is_starred ? (
              <StarFilled style={{ color: "#FACC15" }} />
            ) : (
              <StarOutlined className="text-slate-300 hover:!text-[#FACC15]" />
            )}
          </button>
        </div>

        <div className="flex items-start gap-3 mb-6 pb-5 border-b border-[#f0f3f8]">
          <Avatar size={42} className="!bg-[#246BFE] shrink-0">
            {avatarText}
          </Avatar>
          <div className="min-w-0 flex-1">
            <div className="flex flex-wrap items-center gap-x-2 gap-y-1">
              <span className="font-semibold text-slate-800 text-[14px]">{sender.name}</span>
              <span className="text-[13px] text-slate-400">&lt;{sender.email}&gt;</span>
              <span className="ml-auto text-[12px] text-slate-400 tabular-nums">
                {formatDateTime(detail.received_at)}
              </span>
            </div>
            <div className="text-[13px] text-slate-500 mt-1">
              收件人：{detail.recipients || "-"}
            </div>
          </div>
        </div>

        {workflowReview ? (
          <WorkflowReviewBar
            key={`${detail.id}-${workflowReview.status || "pending"}`}
            initialDraft={stripWorkflowReviewMarker(detail.body || "")}
            loading={workflowReview.loading}
            status={workflowReview.status || "pending"}
            onApprove={workflowReview.onApprove}
            onReject={workflowReview.onReject}
          />
        ) : (
          <div className="text-[14.5px] leading-7 text-slate-700 whitespace-pre-wrap mb-8">
            {isMultiAgentDraft(detail.category)
              ? stripMultiAgentDraftMarker(detail.body || "")
              : detail.body}
          </div>
        )}

        {detail.attachment_meta?.length > 0 && (
          <div className="mb-4">
            <div className="flex items-center gap-2 text-[13px] font-semibold text-slate-700 mb-3">
              <PaperClipOutlined className="text-slate-400" />
              附件 ({detail.attachment_meta.length})
            </div>
            <div className="grid grid-cols-1 xl:grid-cols-2 gap-2.5">
              {detail.attachment_meta.map((file, index) => {
                const badge = fileExtBadge(file.name);
                return (
                  <div
                    key={`${file.name}-${index}`}
                    className="flex items-center gap-3 p-3 rounded-xl border border-[#e8edf5] bg-[#f8fafc] hover:border-[#c9dbff] transition"
                  >
                    <div className={badge.className}>{badge.label}</div>
                    <div className="min-w-0 flex-1">
                      <div className="text-[13px] font-medium text-slate-700 truncate">
                        {file.name}
                      </div>
                      <div className="text-[11px] text-slate-400 mt-0.5">{file.size}</div>
                    </div>
                    <button
                      type="button"
                      className="h-8 w-8 rounded-lg text-slate-400 hover:bg-white hover:text-[#246BFE] transition"
                      onClick={() => {
                        window.open(getAttachmentDownloadUrl(detail.id, index), "_blank");
                      }}
                    >
                      <DownloadOutlined />
                    </button>
                    <button
                      type="button"
                      className="h-8 w-8 rounded-lg text-slate-400 hover:bg-white hover:text-[#246BFE] transition"
                      onClick={() => {
                        window.open(getAttachmentDownloadUrl(detail.id, index), "_blank");
                      }}
                    >
                      <EyeOutlined />
                    </button>
                  </div>
                );
              })}
            </div>
          </div>
        )}
      </div>

      <div className="px-5 py-3 border-t border-[#e8edf5] flex flex-wrap items-center gap-2 shrink-0 bg-[#fbfcfe] sticky bottom-0 z-10">
        {onSmartProcess && (!workflowReview || workflowReview.status !== "pending") ? (
          <Button
            className="email-action-btn"
            type="primary"
            icon={<ThunderboltOutlined />}
            loading={smartProcessing}
            onClick={onSmartProcess}
          >
            智能处理
          </Button>
        ) : null}
        <Button className="email-action-btn" icon={<FormOutlined className="text-[#246BFE]" />} onClick={onReply}>
          回复
        </Button>
        <Button className="email-action-btn" icon={<RetweetOutlined className="text-[#246BFE]" />} onClick={onReplyAll}>
          全部回复
        </Button>
        <Button className="email-action-btn" icon={<ShareAltOutlined className="text-[#246BFE]" />} onClick={onForward}>
          转发
        </Button>
        <Button
          className="email-action-btn email-ai-solid-btn"
          type="primary"
          icon={<FormOutlined />}
          onClick={onCreateTask}
        >
          创建任务
        </Button>
        <Dropdown menu={moreMenu} trigger={["click"]} placement="topLeft">
          <Button className="email-action-btn" icon={<EllipsisOutlined />}>
            更多
          </Button>
        </Dropdown>
      </div>
    </section>
  );
}
